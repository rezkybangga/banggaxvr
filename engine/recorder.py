import cv2
import threading
import time
import os
import re
import numpy as np
import subprocess
import shutil
import socket
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMP_DIR = os.path.join(BASE_DIR, 'temp')
BIN_DIR = os.path.join(BASE_DIR, 'bin')
os.makedirs(TEMP_DIR, exist_ok=True)

def auto_detect_substream(main_url):
    """
    Auto-detects and generates the optimal Sub-Stream RTSP URL for Ezviz, Imou, Dahua, Hikvision, etc.
    Using Sub-Stream allows unlimited multi-view in SmartGardu while keeping the official Ezviz/Imou
    mobile apps 100% free for Live View and SD Card Playback without any conflict or limits.
    """
    if not main_url:
        return ""
    url = main_url.strip()
    lower = url.lower()
    
    # 1. Ezviz / Hikvision stream format: /main/ -> /sub/
    if '/main/' in lower:
        return re.sub(r'/main/', '/sub/', url, flags=re.IGNORECASE)
    
    # 2. Hikvision / Ezviz Channels format: Channels/101 -> Channels/102, Channels/1 -> Channels/2
    if 'channels/101' in lower:
        return re.sub(r'channels/101', 'Channels/102', url, flags=re.IGNORECASE)
    if 'channels/1' in lower and 'channels/10' not in lower:
        return re.sub(r'channels/1\b', 'Channels/2', url, flags=re.IGNORECASE)
        
    # 3. Imou / Dahua subtype format: subtype=0 -> subtype=1
    if 'subtype=0' in lower:
        return re.sub(r'subtype=0', 'subtype=1', url, flags=re.IGNORECASE)
        
    # 4. Imou / Dahua live format: /ch0 -> /ch1
    if '/ch0' in lower:
        return re.sub(r'/ch0\b', '/ch1', url, flags=re.IGNORECASE)
        
    # 5. Generic / Tapo / ONVIF: stream1 -> stream2
    if 'stream1' in lower:
        return re.sub(r'stream1', 'stream2', url, flags=re.IGNORECASE)
        
    return url

class EngineManager:
    def __init__(self, app, db):
        self.app = app
        self.db = db
        self.cameras = {}        # camera_id -> Thread
        self.stop_events = {}    # camera_id -> threading.Event
        self.recorders = {}
        self.frames = {}
        self.statuses = {} 
        self.last_accessed = {}  # camera_id -> timestamp
        self.active_viewers = {} # camera_id -> int
        self.viewer_lock = threading.Lock()
        self.ffmpeg_procs = {}   # camera_id -> subprocess.Popen
        self.storage_path = os.path.join(BASE_DIR, 'storage', 'videos')
        
        self.connecting_frames = self._generate_connecting_frames()
        self.fallback_frame = self.connecting_frames[0] if self.connecting_frames else b''

        cleanup_thread = threading.Thread(target=self._cleanup_loop)
        cleanup_thread.daemon = True
        cleanup_thread.start()

    def _generate_connecting_frames(self):
        """Pre-generates 36 frames of ultra-smooth, futuristic CCTV radar connecting animation."""
        frames = []
        w, h = 640, 360
        cx, cy = w // 2, 125
        
        for i in range(36):
            frame = np.zeros((h, w, 3), np.uint8)
            # Background: Dark High-Tech Slate #080C14 (BGR: 20, 12, 8)
            frame[:] = (20, 12, 8)
            
            # Subtle Tech Grid Crosshair Dots
            for gx in (70, 150, 490, 570):
                for gy in (50, 180, 310):
                    cv2.circle(frame, (gx, gy), 1, (42, 30, 20), -1)
                    
            # Futuristic HUD Corner Brackets (Laravel Crimson glow)
            c_col = (45, 35, 190)
            # Top-Left
            cv2.line(frame, (25, 20), (45, 20), c_col, 1)
            cv2.line(frame, (25, 20), (25, 40), c_col, 1)
            # Top-Right
            cv2.line(frame, (w - 25, 20), (w - 45, 20), c_col, 1)
            cv2.line(frame, (w - 25, 20), (w - 25, 40), c_col, 1)
            # Bottom-Left
            cv2.line(frame, (25, h - 20), (45, h - 20), c_col, 1)
            cv2.line(frame, (25, h - 20), (25, h - 40), c_col, 1)
            # Bottom-Right
            cv2.line(frame, (w - 25, h - 20), (w - 45, h - 20), c_col, 1)
            cv2.line(frame, (w - 25, h - 20), (w - 25, h - 40), c_col, 1)
            
            # Sonar Waves Expanding outward from camera lens
            w1_r = int(24 + (i * 2.5) % 45)
            w1_alpha = max(0.0, 1.0 - (w1_r - 24) / 45.0)
            w1_col = (int(25 * w1_alpha), int(35 * w1_alpha), int(220 * w1_alpha))
            cv2.circle(frame, (cx, cy), w1_r, w1_col, 1, cv2.LINE_AA)
            
            w2_r = int(24 + ((i + 18) * 2.5) % 45)
            w2_alpha = max(0.0, 1.0 - (w2_r - 24) / 45.0)
            w2_col = (int(25 * w2_alpha), int(35 * w2_alpha), int(220 * w2_alpha))
            cv2.circle(frame, (cx, cy), w2_r, w2_col, 1, cv2.LINE_AA)
            
            # Rotating Arc 1 (Clockwise Sweep - Laravel Crimson)
            a1 = (i * 10) % 360
            cv2.ellipse(frame, (cx, cy), (46, 46), 0, a1, a1 + 75, (32, 45, 255), 2, cv2.LINE_AA)
            cv2.ellipse(frame, (cx, cy), (46, 46), 0, a1 + 180, a1 + 220, (140, 120, 100), 1, cv2.LINE_AA)
            
            # Scanner sweep tip dot
            rad1 = np.radians(a1 + 75)
            d1x = int(cx + 46 * np.cos(rad1))
            d1y = int(cy + 46 * np.sin(rad1))
            cv2.circle(frame, (d1x, d1y), 3, (60, 90, 255), -1, cv2.LINE_AA)
            
            # Rotating Arc 2 (Counter-Clockwise - Cyber Cyan / Gold)
            a2 = (360 - (i * 12) % 360)
            cv2.ellipse(frame, (cx, cy), (58, 58), 0, a2, a2 + 50, (230, 170, 50), 1, cv2.LINE_AA)
            cv2.ellipse(frame, (cx, cy), (58, 58), 0, a2 + 120, a2 + 155, (90, 75, 60), 1, cv2.LINE_AA)
            cv2.ellipse(frame, (cx, cy), (58, 58), 0, a2 + 240, a2 + 275, (90, 75, 60), 1, cv2.LINE_AA)
            
            # Camera Mount Bracket
            cv2.rectangle(frame, (cx - 16, cy - 38), (cx + 16, cy - 32), (65, 55, 45), -1)
            cv2.line(frame, (cx, cy - 32), (cx, cy - 20), (110, 95, 80), 2, cv2.LINE_AA)
            
            # Camera Dome Housing & Body
            cv2.ellipse(frame, (cx, cy - 6), (26, 16), 0, 180, 360, (48, 38, 28), -1)
            cv2.circle(frame, (cx, cy), 20, (36, 26, 18), -1)
            cv2.circle(frame, (cx, cy), 20, (150, 120, 95), 2, cv2.LINE_AA)
            
            # Camera Lens Ring & Optical Glass
            cv2.circle(frame, (cx, cy + 2), 12, (22, 14, 10), -1)
            cv2.circle(frame, (cx, cy + 2), 12, (215, 185, 155), 1, cv2.LINE_AA)
            cv2.circle(frame, (cx, cy + 2), 7, (10, 6, 4), -1)
            
            # Pulsing Camera Lens Iris
            iris_val = int(170 + 75 * np.sin(i * 0.2))
            cv2.circle(frame, (cx, cy + 2), 4, (35, 45, iris_val), -1)
            cv2.circle(frame, (cx - 2, cy), 2, (255, 255, 255), -1) # Specular highlight
            
            # Camera Status LED (Blinking emerald green)
            led_col = (45, 230, 80) if (i % 12 < 6) else (15, 70, 25)
            cv2.circle(frame, (cx + 15, cy - 9), 3, led_col, -1)
            if i % 12 < 6:
                cv2.circle(frame, (cx + 15, cy - 9), 5, (25, 120, 40), 1, cv2.LINE_AA)
                
            # Signal Bars (4 animated bars)
            sb_x, sb_y = cx - 14, cy - 46
            active_bars = ((i // 4) % 4) + 1
            for b in range(4):
                b_h = 3 + b * 3
                b_col = (45, 210, 85) if b < active_bars else (55, 45, 35)
                cv2.rectangle(frame, (sb_x + b * 7, sb_y + 12 - b_h), (sb_x + b * 7 + 4, sb_y + 12), b_col, -1)
                
            # Typography: Main Modern Title
            t_title = "CONNECTING TO CAMERA..."
            (tw, th), _ = cv2.getTextSize(t_title, cv2.FONT_HERSHEY_DUPLEX, 0.62, 1)
            cv2.putText(frame, t_title, (cx - tw // 2, 212), cv2.FONT_HERSHEY_DUPLEX, 0.62, (255, 255, 255), 1, cv2.LINE_AA)
            
            # Typography: Animated Subtitle with dots
            dots = "." * (((i // 3) % 4) + 1)
            t_sub = f"ESTABLISHING RTSP SUB-STREAM{dots}"
            (sw, sh), _ = cv2.getTextSize(t_sub, cv2.FONT_HERSHEY_SIMPLEX, 0.40, 1)
            cv2.putText(frame, t_sub, (cx - sw // 2, 238), cv2.FONT_HERSHEY_SIMPLEX, 0.40, (45, 65, 255), 1, cv2.LINE_AA)
            
            # Protocol Pill Box (Laravel Slate style)
            p_text = "RTSP TCP  |  ANTI-BENTROK PROTOCOL  |  LIVE BUFFERING"
            (pw, ph), _ = cv2.getTextSize(p_text, cv2.FONT_HERSHEY_SIMPLEX, 0.33, 1)
            p_box_x = cx - pw // 2 - 8
            p_box_y = 260
            cv2.rectangle(frame, (p_box_x, p_box_y), (p_box_x + pw + 16, p_box_y + ph + 8), (35, 26, 18), -1)
            cv2.rectangle(frame, (p_box_x, p_box_y), (p_box_x + pw + 16, p_box_y + ph + 8), (70, 55, 42), 1, cv2.LINE_AA)
            cv2.putText(frame, p_text, (cx - pw // 2, p_box_y + ph + 4), cv2.FONT_HERSHEY_SIMPLEX, 0.33, (180, 160, 140), 1, cv2.LINE_AA)
            
            # Bottom Line: Standby Reconnect engine with live pulse
            b_dot_col = (35, 210, 80) if (i % 8 < 4) else (20, 90, 35)
            cv2.circle(frame, (cx - 118, 318), 3, b_dot_col, -1)
            cv2.putText(frame, "STANDBY AUTO-RECONNECT ENGINE ACTIVE", (cx - 108, 321), cv2.FONT_HERSHEY_SIMPLEX, 0.33, (130, 130, 130), 1, cv2.LINE_AA)
            
            _, buf = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            frames.append(buf.tobytes())
            
        return frames

    def get_connecting_frame(self, index=0):
        if hasattr(self, 'connecting_frames') and self.connecting_frames:
            return self.connecting_frames[index % len(self.connecting_frames)]
        return self.fallback_frame

    def add_viewer(self, camera_id):
        with self.viewer_lock:
            cnt = self.active_viewers.get(camera_id, 0) + 1
            self.active_viewers[camera_id] = cnt
            self.last_accessed[camera_id] = time.time()
        self.start_camera(camera_id)

    def remove_viewer(self, camera_id):
        with self.viewer_lock:
            cnt = max(0, self.active_viewers.get(camera_id, 1) - 1)
            self.active_viewers[camera_id] = cnt
            self.last_accessed[camera_id] = time.time()

    def get_viewer_count(self, camera_id):
        with self.viewer_lock:
            return self.active_viewers.get(camera_id, 0)

    def _cleanup_loop(self):
        """
        Background maintenance loop:
        1. FIFO Ring Buffer Auto-Overwrite: When disk space is low (< 5GB or < 5%),
           automatically purges the oldest recordings so recording continues 24/7 uninterrupted.
        2. Retention Policy: Deletes files older than specified days if retention > 0.
        """
        while True:
            try:
                base_path = self._get_storage_dir()
                if os.path.exists(base_path):
                    # 1. AUTO-OVERWRITE FIFO RING BUFFER
                    try:
                        usage = shutil.disk_usage(base_path)
                        free_gb = usage.free / (1024 ** 3)
                        free_percent = (usage.free / usage.total) * 100 if usage.total > 0 else 100

                        with self.app.app_context():
                            from models import SystemSetting
                            auto_replace = SystemSetting.get('auto_replace', 'true').lower() == 'true'
                            min_free_gb = float(SystemSetting.get('min_free_gb', '5.0'))

                        if auto_replace and (free_gb < min_free_gb or free_percent < 5.0):
                            all_recordings = []
                            for root, _, files in os.walk(base_path):
                                for f in files:
                                    if f.endswith('.mp4'):
                                        fp = os.path.join(root, f)
                                        try:
                                            all_recordings.append((fp, os.path.getmtime(fp), os.path.getsize(fp)))
                                        except Exception:
                                            pass

                            # Sort recordings from oldest to newest (FIFO)
                            all_recordings.sort(key=lambda x: x[1])

                            target_free = (min_free_gb + 2.0) * (1024 ** 3)
                            freed_bytes = 0

                            for fp, mtime, fsize in all_recordings:
                                current_free = usage.free + freed_bytes
                                if current_free >= target_free:
                                    break
                                try:
                                    os.remove(fp)
                                    freed_bytes += fsize
                                    print(f"[FIFO Auto-Replace] Disk low ({free_gb:.1f}GB free). Overwriting oldest: {os.path.basename(fp)} ({fsize / 1024 / 1024:.1f} MB)")
                                except Exception as del_err:
                                    print(f"[FIFO Auto-Replace Error] {del_err}")
                    except Exception as disk_err:
                        pass

                    # 2. RETENTION PERIOD (DAYS)
                    with self.app.app_context():
                        from models import SystemSetting
                        retention = int(SystemSetting.get('retention_days', '7'))

                    if retention > 0:
                        now = time.time()
                        cutoff = now - (retention * 86400)
                        for cam_folder in os.listdir(base_path):
                            folder_path = os.path.join(base_path, cam_folder)
                            if os.path.isdir(folder_path):
                                for file in os.listdir(folder_path):
                                    if file.endswith('.mp4'):
                                        file_path = os.path.join(folder_path, file)
                                        try:
                                            if os.path.getmtime(file_path) < cutoff:
                                                os.remove(file_path)
                                        except Exception:
                                            pass
            except Exception:
                pass
            time.sleep(60)

    def _get_storage_dir(self):
        with self.app.app_context():
            from models import SystemSetting
            strategy = SystemSetting.get('storage_strategy', 'local')
            if strategy == 'gdrive':
                path = SystemSetting.get('gdrive_path', 'G:\\My Drive\\XVR_Records')
            elif strategy == 'nas':
                path = SystemSetting.get('nas_path', '\\\\192.168.1.100\\cctv_storage')
            else:
                path = SystemSetting.get('local_path', 'storage/videos')
                
            if not os.path.isabs(path):
                path = os.path.join(BASE_DIR, path)
            try:
                os.makedirs(path, exist_ok=True)
            except Exception as e:
                print(f"[Storage Warning] Could not access '{path}': {e}. Falling back to default project storage.")
                fallback = os.path.join(BASE_DIR, 'storage', 'videos')
                os.makedirs(fallback, exist_ok=True)
                path = fallback
            self.storage_path = path
            return path

    def update_storage_path(self, new_path, strategy='local'):
        """Applies a new storage path, validates it, and restarts recording cameras."""
        if not os.path.isabs(new_path):
            new_path = os.path.join(BASE_DIR, new_path)
        try:
            os.makedirs(new_path, exist_ok=True)
            self.storage_path = new_path
            print(f"[Engine] Storage path successfully changed to: {new_path}")

            with self.app.app_context():
                from models import Camera
                cams = Camera.query.filter_by(is_recording=True).all()
                for c in cams:
                    self.restart_camera(c.id)
            return True, f"Penyimpanan berhasil dipindahkan ke: {new_path}"
        except Exception as e:
            return False, f"Gagal mengakses folder '{new_path}': {str(e)}"

    def start_camera(self, camera_id):
        self.last_accessed[camera_id] = time.time()
        
        # Check if thread is alive
        existing_thread = self.cameras.get(camera_id)
        if existing_thread is not None and existing_thread.is_alive():
            return
            
        self.frames[camera_id] = self.fallback_frame
        self.statuses[camera_id] = "Connecting..."
        stop_event = threading.Event()
        self.stop_events[camera_id] = stop_event
        
        thread = threading.Thread(target=self._ffmpeg_loop, args=(camera_id, stop_event))
        thread.daemon = True
        thread.start()
        self.cameras[camera_id] = thread

    def stop_camera(self, camera_id):
        if camera_id in self.stop_events:
            self.stop_events[camera_id].set()
        if camera_id in self.ffmpeg_procs:
            try:
                self.ffmpeg_procs[camera_id].terminate()
            except:
                pass
            self.ffmpeg_procs.pop(camera_id, None)
        self.cameras.pop(camera_id, None)
        self.statuses[camera_id] = "Stopped"

    def restart_camera(self, camera_id):
        self.stop_camera(camera_id)
        time.sleep(0.5)
        with self.app.app_context():
            from models import Camera
            cam = Camera.query.get(camera_id)
            if cam and (cam.is_recording or self.get_viewer_count(camera_id) > 0):
                self.start_camera(camera_id)

    def _ffmpeg_loop(self, camera_id, stop_event):
        base_path = self._get_storage_dir()
        cam_dir = os.path.join(base_path, str(camera_id))
        ffmpeg_bin = os.path.join(BIN_DIR, 'ffmpeg.exe')
        jpg_path = os.path.join(TEMP_DIR, f'cam_{camera_id}.jpg')
        
        while not stop_event.is_set():
            # Query fresh camera config
            with self.app.app_context():
                from models import Camera
                cam = Camera.query.get(camera_id)
                if not cam:
                    break
                is_recording = bool(cam.is_recording)
                stream_url = cam.stream_url
                sub_stream_url = cam.sub_stream_url

            if is_recording:
                os.makedirs(cam_dir, exist_ok=True)

            # On-Demand Logic: If NOT recording, and no viewers active in last 4s, stay in Standby!
            if not is_recording:
                viewers = self.get_viewer_count(camera_id)
                last_seen = self.last_accessed.get(camera_id, 0)
                if viewers == 0 and (time.time() - last_seen > 4):
                    self.statuses[camera_id] = "Standby (Idle)"
                    time.sleep(1)
                    continue

            # PRO RESOLUTION SELECTION (Anti-Bentrok Ezviz & Imou):
            # For Live View, ALWAYS use Sub-Stream so the Ezviz/Imou phone app has zero limits!
            if not is_recording:
                target_url = sub_stream_url if sub_stream_url else auto_detect_substream(stream_url)
            else:
                target_url = sub_stream_url if sub_stream_url else stream_url

            self.statuses[camera_id] = "Live (Recording)" if is_recording else "Live"
            
            cmd = [
                ffmpeg_bin,
                '-y',
                '-rtsp_transport', 'tcp',
                '-timeout', '5000000',
                '-fflags', 'nobuffer+discardcorrupt',
                '-flags', 'low_delay',
                '-i', target_url
            ]
            
            if is_recording:
                filename = os.path.join(cam_dir, f"cam_{camera_id}_%Y%m%d_%H%M%S.mp4")
                cmd.extend([
                    '-c:v', 'copy', '-c:a', 'copy', 
                    '-f', 'segment', '-segment_time', '600', '-reset_timestamps', '1', '-strftime', '1', filename
                ])
                
            cmd.extend([
                '-update', '1', '-r', '15', '-q:v', '2', jpg_path
            ])
            
            try:
                proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.ffmpeg_procs[camera_id] = proc
                
                while proc.poll() is None:
                    if stop_event.is_set():
                        proc.terminate()
                        break
                        
                    # Check if all viewers disconnected from Live View
                    if not is_recording:
                        viewers = self.get_viewer_count(camera_id)
                        last_seen = self.last_accessed.get(camera_id, 0)
                        if viewers == 0 and (time.time() - last_seen > 4):
                            proc.terminate()
                            try:
                                proc.wait(timeout=2)
                            except:
                                proc.kill()
                            break
                            
                    time.sleep(1)
                    
            except Exception as e:
                self.statuses[camera_id] = "Error"
            
            if stop_event.is_set():
                break

            if not is_recording and self.get_viewer_count(camera_id) == 0:
                self.statuses[camera_id] = "Standby (Idle)"
                time.sleep(1)
            else:
                self.statuses[camera_id] = "Reconnecting..."
                # Auto-healing: If camera IP changed by router DHCP, automatically locate and update it
                self.auto_heal_camera_ip(camera_id)
                time.sleep(2) 

        self.statuses[camera_id] = "Stopped"

    def auto_heal_camera_ip(self, camera_id):
        """
        DHCP Auto-Healing:
        If a CCTV camera's IP changes due to router DHCP lease renewal or reboot,
        this method scans the local network ARP table for active RTSP ports (554),
        verifies the stream with the camera's credentials, and automatically updates
        the database and URLs so streaming resumes seamlessly with zero downtime!
        """
        try:
            with self.app.app_context():
                from models import Camera, db
                cam = Camera.query.get(camera_id)
                if not cam or not cam.stream_url:
                    return False
                
                # Extract current credentials, IP and port
                match = re.search(r'rtsp://([^:]+):([^@]+)@([\d\.]+):(\d+)(.*)', cam.stream_url)
                if not match:
                    return False
                    
                user, password, old_ip, port, path = match.groups()
                
                # Check if old_ip is really down on port 554
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(0.3)
                is_old_alive = (s.connect_ex((old_ip, int(port))) == 0)
                s.close()
                if is_old_alive:
                    return False # Old IP is still up, failure might be temporary stream glitch
                    
                print(f"[Auto-Healing] Camera {camera_id} at {old_ip} unreachable! Scanning network for new IP...")
                
                # Scan active ARP table IPs
                arp_out = subprocess.run(['arp', '-a'], capture_output=True, text=True, timeout=2).stdout
                subnet_prefix = ".".join(old_ip.split(".")[:3])
                found_ips = set(re.findall(rf'({re.escape(subnet_prefix)}\.\d+)', arp_out))
                
                candidates = [ip for ip in found_ips if ip != old_ip and not ip.endswith('.255')]
                ffmpeg_bin = os.path.join(BIN_DIR, 'ffmpeg.exe')
                
                for cand_ip in candidates:
                    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    sock.settimeout(0.25)
                    port_open = (sock.connect_ex((cand_ip, int(port))) == 0)
                    sock.close()
                    
                    if port_open:
                        test_url = f"rtsp://{user}:{password}@{cand_ip}:{port}{path}"
                        probe_cmd = [
                            ffmpeg_bin,
                            '-rtsp_transport', 'tcp',
                            '-timeout', '1500000',
                            '-i', test_url,
                            '-t', '1',
                            '-f', 'null', '-'
                        ]
                        res = subprocess.run(probe_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
                        if res.returncode == 0:
                            print(f"[Auto-Healing] SUCCESS! Found Camera {camera_id} moved from {old_ip} to {cand_ip}!")
                            new_stream = re.sub(rf'@{re.escape(old_ip)}:{port}', f'@{cand_ip}:{port}', cam.stream_url)
                            if cam.sub_stream_url:
                                cam.sub_stream_url = re.sub(rf'@{re.escape(old_ip)}:{port}', f'@{cand_ip}:{port}', cam.sub_stream_url)
                            if old_ip in cam.name:
                                cam.name = cam.name.replace(old_ip, cand_ip)
                            cam.stream_url = new_stream
                            db.session.commit()
                            return True
        except Exception as e:
            print(f"[Auto-Healing Error] {e}")
        return False

    def get_status(self, camera_id):
        status = self.statuses.get(camera_id, "Stopped")
        if status.startswith("Live"):
            jpg_path = os.path.join(TEMP_DIR, f'cam_{camera_id}.jpg')
            if not os.path.exists(jpg_path):
                return "Connecting..."
            if time.time() - os.path.getmtime(jpg_path) > 6:
                return "Reconnecting..."
        return status

    def generate_frames(self, camera_id):
        self.add_viewer(camera_id)
        jpg_path = os.path.join(TEMP_DIR, f'cam_{camera_id}.jpg')
        anim_idx = 0
        
        try:
            while True:
                self.last_accessed[camera_id] = time.time()
                
                try:
                    if os.path.exists(jpg_path):
                        if time.time() - os.path.getmtime(jpg_path) > 6:
                            connecting_frame = self.get_connecting_frame(anim_idx)
                            anim_idx += 1
                            yield (b'--frame\r\n' b'Content-Type: image/jpeg\r\n\r\n' + connecting_frame + b'\r\n')
                            time.sleep(0.06)
                            continue
                            
                        with open(jpg_path, 'rb') as f:
                            frame = f.read()
                            
                        # VALIDATE JPEG INTEGRITY to prevent black/broken frames!
                        if len(frame) > 1000 and frame.startswith(b'\xff\xd8') and frame.endswith(b'\xff\xd9'):
                            anim_idx = 0
                            yield (b'--frame\r\n' b'Content-Type: image/jpeg\r\n\r\n' + frame + b'\r\n')
                    else:
                        # Feed animated modern CCTV connecting frame
                        connecting_frame = self.get_connecting_frame(anim_idx)
                        anim_idx += 1
                        yield (b'--frame\r\n' b'Content-Type: image/jpeg\r\n\r\n' + connecting_frame + b'\r\n')
                        time.sleep(0.06)
                        continue
                except (GeneratorExit, StopIteration):
                    # Client browser closed connection or removed camera slot!
                    break
                except Exception:
                    pass
                    
                time.sleep(0.06)
        finally:
            self.remove_viewer(camera_id)
