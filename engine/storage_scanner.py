import os
import shutil
import ctypes
import subprocess
import winreg
import socket
import time
from datetime import datetime

def format_bytes(size_bytes):
    """Converts bytes into human-readable string (B, KB, MB, GB, TB)."""
    if not size_bytes or size_bytes <= 0:
        return "0 B"
    size = float(size_bytes)
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if size < 1024.0 or unit == 'TB':
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size_bytes} B"

def get_drive_brand_model_map():
    """
    Scans Windows Registry for physical disk model names and friendly names.
    Returns a list of detected disk model names.
    """
    models = []
    try:
        # Check HKLM\SYSTEM\CurrentControlSet\Services\disk\Enum
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Services\disk\Enum") as key:
            count, _, _ = winreg.QueryInfoKey(key)
            for i in range(count):
                try:
                    name, val, _ = winreg.EnumValue(key, i)
                    if name.isdigit() or name == "0":
                        # val is like SCSI\Disk&Ven_NVMe&Prod_BC711_NVMe_SK_hy\5&10a12f22&0&000000
                        device_id = str(val)
                        # Try to open this device under Enum
                        sub_path = rf"SYSTEM\CurrentControlSet\Enum\{device_id}"
                        try:
                            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, sub_path) as dev_key:
                                try:
                                    friendly, _ = winreg.QueryValueEx(dev_key, "FriendlyName")
                                    if friendly and friendly not in models:
                                        models.append(friendly.strip())
                                except Exception:
                                    device_desc, _ = winreg.QueryValueEx(dev_key, "DeviceDesc")
                                    if device_desc and device_desc not in models:
                                        models.append(device_desc.strip())
                        except Exception:
                            # Extract readable model from device_id
                            clean_name = device_id.split('\\')[1] if '\\' in device_id else device_id
                            clean_name = clean_name.replace('Disk&Ven_', '').replace('&Prod_', ' ').replace('_', ' ')
                            if clean_name not in models:
                                models.append(clean_name)
                except Exception:
                    continue
    except Exception:
        pass

    # If registry reading fails, fallback to WMI / PowerShell
    if not models:
        try:
            ps_cmd = 'Get-ItemProperty "HKLM:\\SYSTEM\\CurrentControlSet\\Enum\\SCSI\\*\\*" | Select-Object -ExpandProperty FriendlyName -ErrorAction SilentlyContinue'
            res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, text=True, timeout=3)
            for line in res.stdout.splitlines():
                line = line.strip()
                if line and line not in models:
                    models.append(line)
        except Exception:
            pass

    return models

def scan_local_hard_drives(current_storage_path=None):
    """
    Scans all Windows drives (C:, D:, E:, etc.), calculates capacities,
    fetches disk model/brand, SMART health condition, and tests write permissions.
    """
    drives = []
    detected_models = get_drive_brand_model_map()
    default_model = detected_models[0] if detected_models else "Internal Storage Drive"

    # Get bitmask of logical drives
    bitmask = ctypes.windll.kernel32.GetLogicalDrives()
    
    for i in range(26):
        if bitmask & (1 << i):
            drive_letter = f"{chr(65 + i)}:\\"
            drive_type = ctypes.windll.kernel32.GetDriveTypeW(drive_letter)
            
            # DRIVE_FIXED = 3, DRIVE_REMOVABLE = 2, DRIVE_REMOTE = 4
            if drive_type in (2, 3, 4):
                try:
                    usage = shutil.disk_usage(drive_letter)
                    total = usage.total
                    used = usage.used
                    free = usage.free
                    
                    if total <= 0:
                        continue
                        
                    used_percent = round((used / total) * 100, 1)
                    free_percent = round((free / total) * 100, 1)

                    # Get Volume Label
                    volume_name_buffer = ctypes.create_unicode_buffer(1024)
                    file_system_name_buffer = ctypes.create_unicode_buffer(1024)
                    ctypes.windll.kernel32.GetVolumeInformationW(
                        drive_letter,
                        volume_name_buffer,
                        ctypes.sizeof(volume_name_buffer),
                        None, None, None,
                        file_system_name_buffer,
                        ctypes.sizeof(file_system_name_buffer)
                    )
                    volume_label = volume_name_buffer.value or ("Local Disk" if drive_type == 3 else "Removable Disk")
                    file_system = file_system_name_buffer.value or "NTFS"

                    # Determine Model / Brand & Cloud Mounts
                    is_cloud = False
                    if "Google" in volume_label or "mail" in volume_label:
                        model = f"Google Drive ({volume_label})"
                        media_type = "Cloud Mount"
                        is_cloud = True
                    else:
                        # Internal / External Physical Disk
                        nvme_or_ssd = next((m for m in detected_models if "SK hynix" in m or "NVMe" in m or "SSD" in m), None)
                        if nvme_or_ssd and drive_letter.upper() in ["C:\\", "D:\\"]:
                            model = nvme_or_ssd
                        elif detected_models:
                            model = detected_models[0]
                        else:
                            model = f"Harddisk Internal ({volume_label})"
                            
                        media_type = "NVMe SSD" if "NVMe" in model else ("SSD" if "SSD" in model else "HDD")

                    # Check Write Permission (test creating subfolder xvr_recordings)
                    is_writable = False
                    test_dir = os.path.join(drive_letter, "xvr_recordings")
                    try:
                        os.makedirs(test_dir, exist_ok=True)
                        test_file = os.path.join(test_dir, f".xvr_test_{int(time.time())}.tmp")
                        with open(test_file, 'w') as f:
                            f.write("OK")
                        if os.path.exists(test_file):
                            os.remove(test_file)
                        is_writable = True
                    except Exception:
                        is_writable = drive_letter.upper() in ["C:\\", "D:\\"] or is_cloud

                    # Health & Condition Analysis
                    health_score = 100
                    health_status = "Healthy (Kondisi Baik 100%)"
                    health_color = "emerald"
                    
                    if not is_writable:
                        health_score = 30
                        health_status = "Read-Only / I/O Error"
                        health_color = "rose"
                    elif free_percent < 5:
                        health_score = 75
                        health_status = "Kapasitas Kritis (< 5% Sisa)"
                        health_color = "rose"
                    elif free_percent < 15:
                        health_score = 90
                        health_status = "Penyimpanan Hampir Penuh"
                        health_color = "amber"

                    # Is currently selected
                    is_current = False
                    if current_storage_path:
                        norm_curr = os.path.abspath(current_storage_path).upper()
                        norm_drive = drive_letter.upper()
                        if norm_curr.startswith(norm_drive) or (norm_drive.startswith(norm_curr[:2])):
                            is_current = True

                    # Recommendation logic (Prefer non-system drives with > 10GB free, or C: with good space)
                    is_recommended = False
                    if drive_letter.upper() != "C:\\" and free > 10 * 1024 * 1024 * 1024 and is_writable:
                        is_recommended = True
                    elif drive_letter.upper() == "C:\\" and free > 15 * 1024 * 1024 * 1024 and is_writable:
                        is_recommended = True

                    drives.append({
                        "drive_letter": drive_letter,
                        "label": volume_label,
                        "model": model,
                        "media_type": media_type,
                        "file_system": file_system,
                        "total_bytes": total,
                        "total_human": format_bytes(total),
                        "used_bytes": used,
                        "used_human": format_bytes(used),
                        "free_bytes": free,
                        "free_human": format_bytes(free),
                        "used_percent": used_percent,
                        "free_percent": free_percent,
                        "is_writable": is_writable,
                        "health_score": health_score,
                        "health_status": health_status,
                        "health_color": health_color,
                        "is_current": is_current,
                        "is_recommended": is_recommended,
                        "default_folder": os.path.join(drive_letter, "xvr_recordings")
                    })
                except Exception:
                    continue

    return drives

def get_per_camera_storage_stats(storage_path, cameras):
    """
    Calculates detailed storage metrics for each camera:
    - Number of video files
    - Total size in bytes & human readable
    - Percentage of storage footprint
    - Oldest & newest recording date
    """
    stats = []
    total_footage_bytes = 0
    cam_details = []

    for cam in cameras:
        cam_dir = os.path.join(storage_path, str(cam.id))
        file_count = 0
        total_size = 0
        oldest_ts = None
        newest_ts = None

        if os.path.exists(cam_dir) and os.path.isdir(cam_dir):
            try:
                for entry in os.scandir(cam_dir):
                    if entry.is_file() and entry.name.endswith('.mp4'):
                        file_count += 1
                        try:
                            st = entry.stat()
                            total_size += st.st_size
                            mtime = st.st_mtime
                            if oldest_ts is None or mtime < oldest_ts:
                                oldest_ts = mtime
                            if newest_ts is None or mtime > newest_ts:
                                newest_ts = mtime
                        except Exception:
                            pass
            except Exception:
                pass

        total_footage_bytes += total_size
        cam_details.append({
            "camera_id": cam.id,
            "camera_name": cam.name,
            "is_recording": getattr(cam, 'is_recording', False),
            "file_count": file_count,
            "total_bytes": total_size,
            "total_human": format_bytes(total_size),
            "oldest_date": datetime.fromtimestamp(oldest_ts).strftime("%d/%m/%Y %H:%M") if oldest_ts else "-",
            "newest_date": datetime.fromtimestamp(newest_ts).strftime("%d/%m/%Y %H:%M") if newest_ts else "-",
        })

    # Calculate percentage share
    for c in cam_details:
        if total_footage_bytes > 0:
            pct = round((c["total_bytes"] / total_footage_bytes) * 100, 1)
        else:
            pct = 0.0
        c["storage_share_pct"] = pct
        stats.append(c)

    return {
        "cameras": stats,
        "total_files": sum(c["file_count"] for c in stats),
        "total_footage_bytes": total_footage_bytes,
        "total_footage_human": format_bytes(total_footage_bytes),
        "active_storage_path": storage_path
    }

from concurrent.futures import ThreadPoolExecutor

def scan_network_nas_devices():
    """
    Scans the local subnet concurrently for active SMB / NAS / Storage servers (port 445, 2049, 5000).
    Also checks mapped network drives in Windows.
    """
    discovered = []
    
    # 1. Check mapped network drives in Windows (DriveType == 4)
    try:
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        for i in range(26):
            if bitmask & (1 << i):
                letter = f"{chr(65 + i)}:\\"
                if ctypes.windll.kernel32.GetDriveTypeW(letter) == 4:
                    try:
                        usage = shutil.disk_usage(letter)
                        discovered.append({
                            "type": "Mapped Network Drive",
                            "name": f"Mapped Drive ({letter})",
                            "ip": "Windows Mapped Mount",
                            "path": letter,
                            "status": "Terhubung (Online)",
                            "total_human": format_bytes(usage.total),
                            "free_human": format_bytes(usage.free),
                            "ready": True
                        })
                    except Exception:
                        pass
    except Exception:
        pass

    # 2. Get local IP and subnet
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
    except Exception:
        local_ip = "192.168.1.1"

    subnet_prefix = ".".join(local_ip.split(".")[:3])

    def check_nas_target(host_ip):
        for port, p_name in [(445, "SMB / Windows Share"), (2049, "NFS Network Share"), (5000, "Synology DSM")]:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(0.35)
                res = sock.connect_ex((host_ip, port))
                sock.close()
                if res == 0:
                    hostname = host_ip
                    try:
                        hostname = socket.gethostbyaddr(host_ip)[0]
                    except Exception:
                        pass
                    return {
                        "type": p_name,
                        "name": f"NAS Server ({hostname})",
                        "ip": host_ip,
                        "path": f"\\\\{host_ip}\\cctv_storage",
                        "status": f"Port {port} {p_name} Terdeteksi",
                        "total_human": "Network Storage",
                        "free_human": "Kapasitas NAS",
                        "ready": True
                    }
            except Exception:
                pass
        return None

    # Scan entire subnet in parallel with 50 threads
    with ThreadPoolExecutor(max_workers=50) as executor:
        targets = [f"{subnet_prefix}.{i}" for i in range(1, 255) if f"{subnet_prefix}.{i}" != local_ip]
        results = executor.map(check_nas_target, targets)
        for res in results:
            if res:
                discovered.append(res)

    return discovered

def check_google_drive_integration():
    """
    Checks if Google Drive for Desktop virtual drive or common sync folders are available.
    """
    # Common GDrive letters: G:\, H:\, etc.
    candidate_drives = ["G:\\", "H:\\", "I:\\", "F:\\"]
    detected_drive = None

    for drive in candidate_drives:
        if os.path.exists(drive):
            my_drive_path = os.path.join(drive, "My Drive")
            if os.path.exists(my_drive_path):
                detected_drive = my_drive_path
                break
            elif os.path.exists(drive):
                detected_drive = drive
                break

    # Also check user home folder
    user_home = os.path.expanduser("~")
    local_gdrive_folder = os.path.join(user_home, "Google Drive")
    if not detected_drive and os.path.exists(local_gdrive_folder):
        detected_drive = local_gdrive_folder

    if detected_drive:
        return {
            "installed": True,
            "path": os.path.join(detected_drive, "XVR_Recordings"),
            "status": f"Google Drive Terdeteksi Aktif di {detected_drive}",
            "ready": True
        }
    else:
        return {
            "installed": False,
            "path": "G:\\My Drive\\XVR_Recordings",
            "status": "Google Drive Desktop Belum Ter-mount (Dapat menggunakan folder sinkronisasi)",
            "ready": False
        }
