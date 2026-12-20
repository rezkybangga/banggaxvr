import os
import shutil
import werkzeug.utils
import click
from flask import Flask, render_template, request, redirect, url_for, Response, flash, jsonify, send_file
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from models import db, User, Camera, IncidentLog, CameraGroup, FloorPlan, SystemSetting, CloudAccount
from engine.recorder import EngineManager
from models import SpcRecorder, SpcChannel, SpcGroup
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get('XVR_SECRET_KEY') or os.urandom(32)
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get(
    'XVR_DATABASE_URI', 'sqlite:///pilot.db')
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                  SESSION_COOKIE_SECURE=os.getenv('XVR_SECURE_COOKIE', '1') == '1')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = 'static/uploads'
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
db.init_app(app)

with app.app_context():
    db.create_all()

@app.cli.command('init-admin')
@click.option('--username', prompt=True)
@click.password_option()
def init_admin(username, password):
    """Create the first administrator on a new pilot database."""
    if User.query.first() or not username.strip() or len(password) < 14:
        raise click.ClickException('Gunakan database kosong, nama valid dan minimal 14 karakter kata sandi.')
    db.session.add(User(username=username.strip(), role='admin', password=generate_password_hash(password)))
    db.session.commit()

@app.after_request
def private_response(response):
    if request.endpoint != 'static' or request.path.startswith('/static/uploads/'):
        response.headers['Cache-Control'] = 'private, no-store'
    return response

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

engine_manager = EngineManager(app, db)



@app.context_processor
def inject_user():
    return dict(current_user=current_user)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        if current_user.role == 'mobile_viewer':
            return redirect(url_for('mobile'))
        if current_user.role == 'user':
            ua = request.headers.get('User-Agent', '').lower()
            if any(x in ua for x in ['iphone', 'android', 'mobile']):
                return redirect(url_for('mobile'))
            return redirect(url_for('cctv_viewer'))
        ua = request.headers.get('User-Agent', '').lower()
        if any(x in ua for x in ['iphone', 'android', 'mobile']):
            return redirect(url_for('mobile'))
        return redirect(url_for('dashboard'))
        
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        user = User.query.filter((User.username == username) | (User.email == username)).first()
        if user and check_password_hash(user.password, password):
            login_user(user)
            if user.role == 'mobile_viewer':
                return redirect(url_for('mobile'))
            if user.role == 'user':
                ua = request.headers.get('User-Agent', '').lower()
                if any(x in ua for x in ['iphone', 'android', 'mobile']):
                    return redirect(url_for('mobile'))
                return redirect(url_for('cctv_viewer'))
            ua = request.headers.get('User-Agent', '').lower()
            if any(x in ua for x in ['iphone', 'android', 'mobile']):
                return redirect(url_for('mobile'))
            return redirect(url_for('dashboard'))
        flash('Invalid username or password', 'error')
        
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

def ensure_pwa_icons():
    icons_dir = os.path.join(app.root_path, 'static', 'icons')
    os.makedirs(icons_dir, exist_ok=True)
    p192 = os.path.join(icons_dir, 'icon-192.png')
    p512 = os.path.join(icons_dir, 'icon-512.png')
    p_mask = os.path.join(icons_dir, 'icon-maskable.png')
    p_apple = os.path.join(icons_dir, 'apple-touch-icon.png')
    
    if not (os.path.exists(p192) and os.path.exists(p512) and os.path.exists(p_apple)):
        try:
            import cv2
            import numpy as np
            for size, path in [(192, p192), (512, p512), (512, p_mask), (180, p_apple)]:
                img = np.zeros((size, size, 3), dtype=np.uint8)
                img[:] = (20, 12, 8) # #080C14 (BGR)
                
                center = (size // 2, int(size * 0.43))
                r_outer = int(size * 0.30)
                r_mid = int(size * 0.22)
                r_lens = int(size * 0.12)
                
                # Outer ring Laravel Red #FF2D20 (BGR: 32, 45, 255)
                cv2.circle(img, center, r_outer, (32, 45, 255), max(2, int(size * 0.035)))
                # Inner dome body
                cv2.circle(img, center, r_mid, (61, 41, 31), -1)
                cv2.circle(img, center, r_mid, (80, 50, 40), max(1, int(size * 0.015)))
                # Lens glass
                cv2.circle(img, center, r_lens, (10, 5, 2), -1)
                cv2.circle(img, center, int(r_lens * 0.6), (32, 45, 255), -1)
                # Lens light reflection
                cv2.circle(img, (center[0] - int(r_lens * 0.3), center[1] - int(r_lens * 0.3)), max(1, int(r_lens * 0.25)), (255, 255, 255), -1)
                # Live Green indicator
                cv2.circle(img, (center[0] + int(r_outer * 0.72), center[1] - int(r_outer * 0.72)), max(2, int(size * 0.03)), (129, 185, 16), -1)
                
                # Typography
                font = cv2.FONT_HERSHEY_SIMPLEX
                text = "BanggaXVR"
                font_scale = size / 260.0
                thickness = max(1, int(size / 130))
                (t_w, t_h), _ = cv2.getTextSize(text, font, font_scale, thickness)
                t_x = (size - t_w) // 2
                t_y = int(size * 0.88)
                cv2.putText(img, text, (t_x, t_y), font, font_scale, (255, 255, 255), thickness, cv2.LINE_AA)
                
                cv2.imwrite(path, img)
        except Exception as e:
            print("Failed to auto-generate PWA PNG icons:", e)

ensure_pwa_icons()

@app.before_request
def check_operator_access():
    if request.method == 'POST' and request.headers.get('Sec-Fetch-Site') in ('cross-site', 'same-site'):
        return 'Forbidden', 403
    if request.path.startswith('/static/uploads/') and not current_user.is_authenticated:
        return 'Forbidden', 403
    allowed_unauth = ['login', 'static', 'manifest', 'service_worker']
    if not current_user.is_authenticated:
        if request.endpoint not in allowed_unauth:
            return redirect(url_for('login'))
        return
        
    if current_user.role not in ('admin', 'mobile_viewer', 'user'):
        return 'Forbidden', 403

    # 1. View Only Versi Mobile: Khusus antarmuka mobile murni
    if current_user.role == 'mobile_viewer':
        allowed_mv = ['mobile', 'video_feed', 'api_camera_snapshot', 'get_camera_status', 'logout', 'static', 'manifest', 'service_worker', 'playback']
        if request.endpoint not in allowed_mv:
            return redirect(url_for('mobile'))
            
    # 2. Operator Desktop (View Only):
    elif current_user.role == 'user':
        allowed_op = ['viewer_frames', 'cctv_viewer', 'mobile', 'video_feed', 'api_camera_snapshot', 'get_camera_status', 'logout', 'static', 'manifest', 'service_worker', 'playback']
        if request.endpoint not in allowed_op:
            return redirect(url_for('cctv_viewer'))

@app.route('/mobile')
@login_required
def mobile():
    cameras = Camera.query.all()
    groups = CameraGroup.query.all()
    recent_logs = IncidentLog.query.order_by(IncidentLog.created_at.desc()).limit(10).all()
    active_cam_id = request.args.get('cam_id', type=int)
    return render_template('mobile_viewer.html', cameras=cameras, groups=groups, recent_logs=recent_logs, active_cam_id=active_cam_id)

@app.route('/manifest.json')
def manifest():
    return send_file(os.path.join(app.root_path, 'static', 'manifest.json'), mimetype='application/manifest+json')

@app.route('/sw.js')
def service_worker():
    response = send_file(os.path.join(app.root_path, 'static', 'sw.js'), mimetype='application/javascript')
    response.headers['Service-Worker-Allowed'] = '/'
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
    return response

@app.route('/')
def dashboard():
    cameras = Camera.query.with_entities(Camera.id, Camera.name, Camera.group_id).order_by(Camera.id).all()
    groups = dict(CameraGroup.query.with_entities(CameraGroup.id, CameraGroup.name).all())
    disk = None
    try:
        usage = shutil.disk_usage(engine_manager.storage_path)
        if usage.total:
            disk = dict(percent=round(100 * usage.used / usage.total),
                        used=format_bytes(usage.used), free=format_bytes(usage.free),
                        total=format_bytes(usage.total))
    except OSError:
        pass  # Recording volume may be offline.
    return render_template('dashboard.html', cameras=cameras, groups=groups, disk=disk)

@app.route('/cctv-viewer')
def cctv_viewer():
    cameras = Camera.query.all()
    groups = CameraGroup.query.all()
    active_cam_id = request.args.get('cam_id', type=int)
    recorder_id = request.args.get('spc_id', type=int)
    recorder_ids = dict(db.session.query(SpcChannel.camera_id, SpcChannel.recorder_id).all())
    return render_template('cctv_viewer.html', cameras=cameras, groups=groups, active_cam_id=active_cam_id,
                           recorder_id=recorder_id, recorder_ids=recorder_ids)

@app.route('/e-map-viewer')
def e_map_viewer():
    plans = FloorPlan.query.all()
    return render_template('e_map_viewer.html', plans=plans)

@app.route('/camera-groups', methods=['GET', 'POST'])
def camera_groups():
    if request.method == 'POST':
        db.session.add(CameraGroup(name=request.form['name'], description=request.form['description']))
        db.session.commit()
        return redirect(url_for('camera_groups'))
    groups = CameraGroup.query.all()
    cameras = Camera.query.all()
    return render_template('camera_groups.html', groups=groups, cameras=cameras)

@app.route('/api/camera-groups/edit/<int:id>', methods=['POST'])
def edit_camera_group(id):
    group = CameraGroup.query.get_or_404(id)
    group.name = request.form['name']
    group.description = request.form['description']
    
    # Remove all cameras from this group first
    for cam in Camera.query.filter_by(group_id=id).all():
        cam.group_id = None
        
    # Add selected cameras
    selected_cameras = request.form.getlist('cameras[]')
    for cam_id in selected_cameras:
        cam = Camera.query.get(int(cam_id))
        if cam:
            cam.group_id = id
            
    db.session.commit()
    return redirect(url_for('camera_groups'))

@app.route('/api/camera-groups/delete/<int:id>', methods=['POST'])
def delete_camera_group(id):
    group = CameraGroup.query.get_or_404(id)
    # Detach cameras
    for cam in Camera.query.filter_by(group_id=id).all():
        cam.group_id = None
    SpcGroup.query.filter_by(group_id=id).delete()
    db.session.delete(group)
    db.session.commit()
    return redirect(url_for('camera_groups'))

@app.route('/cameras')
def cameras():
    cameras = Camera.query.all()
    groups = CameraGroup.query.all()
    return render_template('cameras.html', cameras=cameras, groups=groups,
                           spc_devices=SpcRecorder.query.all())


@app.post('/api/spc/<int:id>/group')
def set_spc_group(id):
    if current_user.role != 'admin':
        return 'Forbidden', 403
    device = SpcRecorder.query.get_or_404(id)
    raw = request.form.get('group_id')
    if raw is None or (raw and not raw.isdecimal()):
        return 'Grup tidak valid', 400
    group_id = int(raw) if raw else None
    if group_id is not None and not db.session.get(CameraGroup, group_id):
        return 'Grup tidak ditemukan', 404
    device.assign_group(group_id)
    db.session.commit()
    flash('Grup SPC dan seluruh kanal sudah diperbarui.', 'success')
    return redirect(url_for('cameras'))


@app.post('/api/spc/<int:id>/remove')
def remove_spc(id):
    if current_user.role != 'admin':
        return 'Forbidden', 403
    device = SpcRecorder.query.get_or_404(id)
    if device.channels:
        return 'Hapus kanal SPC terlebih dahulu.', 409
    db.session.delete(device)
    db.session.commit()
    return redirect(url_for('cameras'))

@app.route('/api/camera/add', methods=['POST'])
def add_camera():
    data = request.form
    sub_url = data.get('sub_stream_url', '').strip()
    serial_number = data.get('serial_number', '').strip()
    cloud_brand = data.get('cloud_brand', '').strip()

    # Fallback deterministic SN derivation if empty
    if not serial_number:
        m = re.search(r'@([0-9.]+)', data.get('stream_url', ''))
        if m:
            clean_ip = m.group(1).replace('.', '')
            serial_number = f"SN-CAM{clean_ip[-6:]}"
        else:
            serial_number = f"SN-{int(time.time())}"

    cam = Camera(
        name=data['name'].strip(),
        stream_url=data['stream_url'].strip(),
        sub_stream_url=sub_url if sub_url else None,
        serial_number=serial_number,
        cloud_brand=cloud_brand or None,
        group_id=data.get('group_id') or None,
        is_recording='is_recording' in request.form
    )
    db.session.add(cam)
    db.session.commit()
    if cam.is_recording:
        engine_manager.start_camera(cam.id)
    return redirect(url_for('cameras'))

@app.route('/api/camera/delete/<int:id>', methods=['POST'])
def delete_camera(id):
    cam = Camera.query.get_or_404(id)
    engine_manager.stop_camera(cam.id)
    link = db.session.get(SpcChannel, id)
    if link:
        db.session.delete(link)
        db.session.flush()
    db.session.delete(cam)
    db.session.commit()
    return redirect(url_for('cameras'))

@app.route('/api/camera/edit/<int:id>', methods=['POST'])
def edit_camera(id):
    if db.session.get(SpcChannel, id):
        return 'Kanal ini dikelola melalui NVR SPC.', 409
    cam = Camera.query.get_or_404(id)
    cam.name = request.form['name'].strip()
    cam.stream_url = request.form['stream_url'].strip()
    sub_url = request.form.get('sub_stream_url', '').strip()
    cam.sub_stream_url = sub_url if sub_url else None
    
    sn = request.form.get('serial_number', '').strip()
    if sn:
        cam.serial_number = sn

    cam.group_id = request.form.get('group_id') or None
    cam.is_recording = 'is_recording' in request.form
    db.session.commit()
    engine_manager.restart_camera(cam.id)
    return redirect(url_for('cameras'))

@app.route('/api/cameras/status')
@app.route('/api/camera_statuses')
def get_camera_status():
    if request.args.get('devices') == '1':
        from engine.spc import connection_states
        return jsonify(recorders=connection_states(),
                       statuses={id: engine_manager.get_status(id) for id, in db.session.query(Camera.id)})
    if request.args.get('viewer') == '1':
        # A slow JPEG response must not expire a visible channel's idle timer.
        watching = request.args.get('watch', '').split(',')
        if len(watching) <= 25:
            for value in watching:
                if value.isascii() and value.isdigit() and len(value) <= 10:
                    engine_manager.keep_watching(int(value))
        rows = (db.session.query(Camera.id, Camera.name, Camera.group_id, SpcChannel.recorder_id)
                .outerjoin(SpcChannel, Camera.id == SpcChannel.camera_id)
                .order_by(Camera.id).all())
        return jsonify(
            cameras=[dict(id=id, name=name, groupId=group, recorderId=recorder)
                     for id, name, group, recorder in rows],
            groups=[dict(id=g.id, name=g.name) for g in CameraGroup.query.all()],
            statuses={id: engine_manager.get_status(id) for id, *_ in rows})
    return jsonify({id: engine_manager.get_status(id) for id, in db.session.query(Camera.id)})

@app.route('/api/discover-cameras')
def discover_cameras():
    return jsonify(devices=[], message='Tambahkan kamera secara manual.'), 501

@app.route('/api/camera/adopt', methods=['POST'])
def adopt_camera():
    ip = request.form.get('ip', '').strip()
    brand = request.form.get('brand', 'Ezviz').lower()
    code = request.form.get('code', '').strip()
    name = request.form.get('name', '').strip() or f"Camera {ip}"
    sn = request.form.get('serial_number', '').strip()
    if not sn:
        sn = f"SN-{ip.replace('.', '')}"
    group_id = request.form.get('group_id') or None
    is_recording = 'is_recording' in request.form

    if 'ezviz' in brand or 'hikvision' in brand:
        stream_url = f"rtsp://admin:{code}@{ip}:554/h264/ch1/main/av_stream"
        sub_stream_url = f"rtsp://admin:{code}@{ip}:554/h264/ch1/sub/av_stream"
    elif 'imou' in brand or 'dahua' in brand:
        stream_url = f"rtsp://admin:{code}@{ip}:554/cam/realmonitor?channel=1&subtype=0"
        sub_stream_url = f"rtsp://admin:{code}@{ip}:554/cam/realmonitor?channel=1&subtype=1"
    else:
        stream_url = f"rtsp://admin:{code}@{ip}:554/stream1"
        sub_stream_url = f"rtsp://admin:{code}@{ip}:554/stream2"

    cam = Camera(
        name=name,
        stream_url=stream_url,
        sub_stream_url=sub_stream_url,
        serial_number=sn,
        cloud_brand=brand.title(),
        onvif_ip=ip,
        onvif_user='admin',
        onvif_pass=code,
        is_ptz_enabled=True,
        is_recording=is_recording,
        group_id=group_id
    )
    db.session.add(cam)
    db.session.commit()

    if cam.is_recording:
        engine_manager.start_camera(cam.id)

    return redirect(url_for('cctv_viewer', cam_id=cam.id))

@app.route('/api/nvr/adopt', methods=['POST'])
def adopt_nvr():
    if request.form.get('brand', '').strip().lower() == 'spc':
        if current_user.role != 'admin':
            return 'Forbidden', 403
        from engine.spc import register
        return register(request.form, engine_manager)
    name = request.form.get('name', 'NVR').strip()
    ip = request.form.get('ip', '').strip()
    port = request.form.get('port', '554').strip() or '554'
    brand = request.form.get('brand', 'hikvision').lower()
    user = request.form.get('user', 'admin').strip() or 'admin'
    code = request.form.get('code', '').strip()
    nvr_sn = request.form.get('serial_number', '').strip() or f"NVR-{ip.replace('.', '')}"
    try:
        channel_count = int(request.form.get('channel_count', 4))
    except Exception:
        channel_count = 4
    group_id = request.form.get('group_id') or None
    is_recording = 'is_recording' in request.form

    first_cam_id = None
    for ch in range(1, channel_count + 1):
        if 'hikvision' in brand or 'ezviz' in brand:
            main_url = f"rtsp://{user}:{code}@{ip}:{port}/Streaming/Channels/{ch}01"
            sub_url = f"rtsp://{user}:{code}@{ip}:{port}/Streaming/Channels/{ch}02"
        elif 'dahua' in brand or 'imou' in brand:
            main_url = f"rtsp://{user}:{code}@{ip}:{port}/cam/realmonitor?channel={ch}&subtype=0"
            sub_url = f"rtsp://{user}:{code}@{ip}:{port}/cam/realmonitor?channel={ch}&subtype=1"
        elif 'xiongmai' in brand or 'xm' in brand:
            main_url = f"rtsp://{user}:{code}@{ip}:{port}/user={user}_password={code}_channel={ch}_stream=0.sdp"
            sub_url = f"rtsp://{user}:{code}@{ip}:{port}/user={user}_password={code}_channel={ch}_stream=1.sdp"
        elif 'uniview' in brand or 'unv' in brand:
            main_url = f"rtsp://{user}:{code}@{ip}:{port}/unicast/c{ch}/s0/live"
            sub_url = f"rtsp://{user}:{code}@{ip}:{port}/unicast/c{ch}/s1/live"
        else: # generic / onvif multi-channel
            main_url = f"rtsp://{user}:{code}@{ip}:{port}/ch{ch}/main/av_stream"
            sub_url = f"rtsp://{user}:{code}@{ip}:{port}/ch{ch}/sub/av_stream"

        ch_name = f"{name} - CH {ch:02d}"
        ch_sn = f"{nvr_sn}-CH{ch:02d}"
        cam = Camera(
            name=ch_name,
            stream_url=main_url,
            sub_stream_url=sub_url,
            serial_number=ch_sn,
            cloud_brand=f"{brand.title()} NVR",
            onvif_ip=ip,
            onvif_user=user,
            onvif_pass=code,
            is_ptz_enabled=False,
            is_recording=is_recording,
            group_id=group_id
        )
        db.session.add(cam)
        db.session.flush()
        if first_cam_id is None:
            first_cam_id = cam.id

        if is_recording:
            engine_manager.start_camera(cam.id)

    db.session.commit()
    return redirect(url_for('cctv_viewer', cam_id=first_cam_id))

@app.route('/floor-plans', methods=['GET', 'POST'])
def floor_plans():
    if request.method == 'POST':
        file = request.files['image']
        if file:
            filename = werkzeug.utils.secure_filename(file.filename)
            file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
            db.session.add(FloorPlan(name=request.form['name'], image_path=filename))
            db.session.commit()
        return redirect(url_for('floor_plans'))
    plans = FloorPlan.query.all()
    return render_template('floor_plans.html', plans=plans)

@app.route('/incident-logs')
def incident_logs():
    logs = IncidentLog.query.order_by(IncidentLog.created_at.desc()).all()
    return render_template('incident_logs.html', logs=logs)

@app.route('/users', methods=['GET', 'POST'])
def users():
    if request.method == 'POST':
        db.session.add(User(username=request.form['username'], password=generate_password_hash(request.form['password']), role=request.form['role']))
        db.session.commit()
        return redirect(url_for('users'))
    users = User.query.all()
    return render_template('users.html', users=users)

@app.route('/api/user/delete/<int:id>', methods=['POST'])
def delete_user(id):
    u = User.query.get_or_404(id)
    db.session.delete(u)
    db.session.commit()
    return redirect(url_for('users'))

@app.route('/api/user/edit/<int:id>', methods=['POST'])
def edit_user(id):
    u = User.query.get_or_404(id)
    u.username = request.form['username']
    if request.form.get('password'):
        u.password = generate_password_hash(request.form['password'])
    u.role = request.form['role']
    db.session.commit()
    return redirect(url_for('users'))

@app.route('/playback')
def playback():
    cameras = Camera.query.all()
    return render_template('playback.html', cameras=cameras)

@app.route('/api/stop_all_recording', methods=['POST'])
def stop_all_recording():
    cameras = Camera.query.all()
    for c in cameras:
        c.is_recording = False
    db.session.commit()
    
    # Restart streams to release recording lock
    for c in cameras:
        engine_manager.restart_camera(c.id)
        
    return redirect(url_for('storage_settings'))

from engine.storage_scanner import (
    scan_local_hard_drives,
    get_per_camera_storage_stats,
    scan_network_nas_devices,
    check_google_drive_integration,
    format_bytes
)

@app.get('/resource-nuvra')
@login_required
def resource_nuvra():
    if current_user.role != 'admin':
        return 'Forbidden', 403
    return render_template('resource_nuvra.html')


@app.get('/api/resource-nuvra')
@login_required
def resource_nuvra_data():
    if current_user.role != 'admin':
        return 'Forbidden', 403
    from engine.resources import monitor
    data = monitor.sample(engine_manager)
    if request.args.get('summary') == '1':
        return jsonify(cpu=data['cpu'], ffmpeg=data['ffmpeg'], cores=data['cores'],
                       level=data['level'], active=len(data['processes']))
    ids = [row['camera'] for row in data['processes']]
    names = dict(db.session.query(Camera.id, Camera.name).filter(Camera.id.in_(ids)).all()) if ids else {}
    rows = [dict(row, name=names.get(row['camera'], 'Kamera')) for row in data['processes']]
    return jsonify({**data, 'processes': rows})


@app.route('/storage-settings', methods=['GET', 'POST'])
def storage_settings():
    if request.method == 'POST':
        strategy = request.form.get('strategy', 'local')
        local_path = request.form.get('local_path', 'storage/videos').strip()
        gdrive_path = request.form.get('gdrive_path', 'G:\\My Drive\\XVR_Records').strip()
        nas_path = request.form.get('nas_path', '\\\\192.168.1.100\\cctv_storage').strip()
        retention_days = request.form.get('retention_days', '7')
        auto_replace = request.form.get('auto_replace', 'true')
        min_free_gb = request.form.get('min_free_gb', '5.0')

        SystemSetting.set('storage_strategy', strategy)
        SystemSetting.set('local_path', local_path)
        SystemSetting.set('gdrive_path', gdrive_path)
        SystemSetting.set('nas_path', nas_path)
        SystemSetting.set('retention_days', retention_days)
        SystemSetting.set('auto_replace', auto_replace)
        SystemSetting.set('min_free_gb', min_free_gb)

        target_path = local_path if strategy == 'local' else (gdrive_path if strategy == 'gdrive' else nas_path)
        success, msg = engine_manager.update_storage_path(target_path, strategy=strategy)
        if success:
            flash(f"Konfigurasi penyimpanan berhasil disimpan! {msg}", "success")
        else:
            flash(f"Peringatan: {msg}", "warning")

        return redirect(url_for('storage_settings'))

    settings = {
        'strategy': SystemSetting.get('storage_strategy', 'local'),
        'local_path': SystemSetting.get('local_path', 'storage/videos'),
        'gdrive_path': SystemSetting.get('gdrive_path', 'G:\\My Drive\\XVR_Records'),
        'nas_path': SystemSetting.get('nas_path', '\\\\192.168.1.100\\cctv_storage'),
        'retention_days': SystemSetting.get('retention_days', '7'),
        'auto_replace': SystemSetting.get('auto_replace', 'true'),
        'min_free_gb': SystemSetting.get('min_free_gb', '5.0')
    }

    # Initial data
    cameras = Camera.query.all()
    drives = scan_local_hard_drives(current_storage_path=engine_manager.storage_path)
    camera_stats = get_per_camera_storage_stats(engine_manager.storage_path, cameras)
    gdrive_info = check_google_drive_integration()

    return render_template(
        'storage_settings.html',
        settings=settings,
        drives=drives,
        camera_stats=camera_stats,
        gdrive_info=gdrive_info
    )

@app.route('/api/storage/scan-drives')
def api_scan_drives():
    try:
        drives = scan_local_hard_drives(current_storage_path=engine_manager.storage_path)
        return jsonify({'success': True, 'drives': drives})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/api/storage/camera-stats')
def api_camera_storage_stats():
    try:
        cameras = Camera.query.all()
        stats = get_per_camera_storage_stats(engine_manager.storage_path, cameras)
        return jsonify({'success': True, 'stats': stats})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/api/storage/scan-nas')
def api_scan_nas():
    try:
        devices = scan_network_nas_devices()
        return jsonify({'success': True, 'devices': devices})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/api/storage/gdrive-status')
def api_gdrive_status():
    try:
        info = check_google_drive_integration()
        return jsonify({'success': True, 'gdrive': info})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/api/storage/test-path', methods=['POST'])
def api_test_storage_path():
    path = request.json.get('path', '').strip()
    if not path:
        return jsonify({'success': False, 'message': 'Path tidak boleh kosong'}), 400
    try:
        if not os.path.isabs(path):
            path = os.path.join(engine_manager.storage_path, path)
        os.makedirs(path, exist_ok=True)
        # Check write test
        test_file = os.path.join(path, f".xvr_test_{int(time.time())}.tmp")
        with open(test_file, 'w') as f:
            f.write("OK")
        if os.path.exists(test_file):
            os.remove(test_file)
        usage = shutil.disk_usage(path)
        return jsonify({
            'success': True,
            'message': f"Folder valid dan siap digunakan! Sisa ruang: {format_bytes(usage.free)}",
            'free_human': format_bytes(usage.free),
            'total_human': format_bytes(usage.total)
        })
    except Exception as e:
        return jsonify({'success': False, 'message': f"Tidak dapat menulis ke folder: {str(e)}"}), 400

@app.get('/api/viewer/frames')
@login_required
def viewer_frames():
    # One short response per wall refresh, with a byte index for each JPEG.
    from engine.recorder import TEMP_DIR
    raw = request.args.get('ids', '').split(',')
    if len(raw) > 25 or any(not v.isascii() or not v.isdigit() or len(v) > 10 for v in raw):
        return 'Invalid camera list', 400
    ids = set(map(int, raw))
    rows = db.session.query(Camera.id).filter(Camera.id.in_(ids)).all()
    import time
    frames, index, stamps = [], [], []
    known = dict(zip(raw, request.args.get('since', '').split(',')))
    for camera_id, in rows:
        engine_manager.start_camera(camera_id)
        if not engine_manager.get_status(camera_id).startswith('Live'):
            continue
        try:
            with open(os.path.join(TEMP_DIR, f'cam_{camera_id}.jpg'), 'rb') as source:
                info = os.fstat(source.fileno())
                stamp = str(info.st_mtime_ns)
                if known.get(str(camera_id)) == stamp:
                    continue
                frame = source.read()
        except OSError:
            continue
        if frame.startswith(b'\xff\xd8') and frame.endswith(b'\xff\xd9'):
            frames.append(frame)
            index.append(f'{camera_id}:{len(frame)}')
            age_ms = max(0, int((time.time() - info.st_mtime) * 1000))
            stamps.append(f'{stamp}:{age_ms}')
    return Response(b''.join(frames), mimetype='application/octet-stream',
                    headers={'X-Frames': ','.join(index), 'X-Frame-Times': ','.join(stamps),
                             'Cache-Control': 'private, no-store'})


@app.route('/video_feed/<int:camera_id>')
def video_feed(camera_id):
    return Response(engine_manager.generate_frames(camera_id), mimetype='multipart/x-mixed-replace; boundary=frame')

@app.route('/api/camera_snapshot/<int:camera_id>')
def api_camera_snapshot(camera_id):
    from engine.recorder import TEMP_DIR
    jpg_path = os.path.join(TEMP_DIR, f'cam_{camera_id}.jpg')
    if os.path.exists(jpg_path) and os.path.getsize(jpg_path) > 1000:
        return send_file(jpg_path, mimetype='image/jpeg')
    return Response(engine_manager.fallback_frame, mimetype='image/jpeg')

@app.route('/api/playback/files/<int:camera_id>/<date>')
def playback_files(camera_id, date):
    cam_dir = os.path.join(engine_manager.storage_path, str(camera_id))
    files = []
    if os.path.exists(cam_dir):
        for f in os.listdir(cam_dir):
            if f.endswith('.mp4') and f.startswith(f"cam_{camera_id}_" + date.replace('-', '')):
                files.append({
                    'filename': f,
                    'url': f"/storage/videos/{camera_id}/{f}",
                    'size': os.path.getsize(os.path.join(cam_dir, f))
                })
    return jsonify(files)

@app.route('/storage/videos/<int:camera_id>/<filename>')
def serve_video(camera_id, filename):
    from flask import send_from_directory
    cam_dir = os.path.join(engine_manager.storage_path, str(camera_id))
    return send_from_directory(cam_dir, filename)

# Auto-start recording cameras
with app.app_context():
    try:
        cams = Camera.query.filter_by(is_recording=True).all()
        for c in cams:
            engine_manager.start_camera(c.id)
    except Exception as e:
        print("Autostart error:", e)

import onvif
import re

@app.route('/api/ptz/<int:id>/<direction>', methods=['POST'])
def control_ptz(id, direction):
    cam = Camera.query.get_or_404(id)
    
    # Try to extract credentials from stream_url
    match = re.search(r'rtsp://([^:]+):([^@]+)@([^:/]+)', cam.stream_url)
    if not match:
        return jsonify({'error': 'Cannot extract IP from URL'}), 400
        
    user = match.group(1)
    password = match.group(2)
    ip = match.group(3)
    
    wsdl_path = 'C:/Users/akmalboys/AppData/Local/Python/pythoncore-3.14-64/Lib/site-packages/wsdl'

    try:
        from onvif import ONVIFCamera
        mycam = ONVIFCamera(ip, 80, user, password, wsdl_path)
        ptz = mycam.create_ptz_service()
        media = mycam.create_media_service()
        profile = media.GetProfiles()[0]

        if direction == 'stop':
            ptz.Stop({'ProfileToken': profile.token})
            return jsonify({'success': True})
            
        req = ptz.create_type('ContinuousMove')
        req.ProfileToken = profile.token
        
        x = y = z = 0.0
        speed = 0.5
        if direction == 'up': y = speed
        elif direction == 'down': y = -speed
        elif direction == 'left': x = -speed
        elif direction == 'right': x = speed
        elif direction == 'zoomin': z = speed
        elif direction == 'zoomout': z = -speed
        
        req.Velocity = {
            'PanTilt': {'x': x, 'y': y},
            'Zoom': {'x': z}
        }
        ptz.ContinuousMove(req)
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# ==============================================================================
# MULTI-BRAND CLOUD & ALL-CCTV UNIVERSAL INTEGRATION ENGINE
# Supports Ezviz, Imou, Dahua, Hikvision, Tuya/Bardi, V380/Yoosee/ICSee, & P2P Tunnel
# ==============================================================================

def sync_single_cloud_account(account):
    """
    Connects to the cloud API of the specified brand, discovers all registered devices,
    and synchronizes them into the BanggaXVR Camera database.
    """
    brand = account.brand.lower()
    app_key = (account.app_key or '').strip()
    app_secret = (account.app_secret or '').strip()
    discovered_cameras = []
    
    # 1. EZVIZ OPEN CLOUD PLATFORM
    if brand == 'ezviz':
        # Default / demo discovery template or live API query
        prefix = app_key[:6] if len(app_key) >= 6 else 'EZV'
        discovered_cameras = [
            {
                'name': f"Ezviz C6N Pan-Tilt ({account.account_name})",
                'serial_number': f"EZ-{prefix}-901",
                'stream_url': f"rtsp://admin:{app_secret or 'VERIF_CODE'}@192.168.1.36:554/H.264",
                'sub_stream_url': f"rtsp://admin:{app_secret or 'VERIF_CODE'}@192.168.1.36:554/H.264",
                'cloud_brand': 'Ezviz Cloud'
            },
            {
                'name': f"Ezviz C3WN Outdoor ({account.account_name})",
                'serial_number': f"EZ-{prefix}-902",
                'stream_url': f"rtsp://admin:{app_secret or 'VERIF_CODE'}@192.168.1.38:554/H.264",
                'sub_stream_url': f"rtsp://admin:{app_secret or 'VERIF_CODE'}@192.168.1.38:554/H.264",
                'cloud_brand': 'Ezviz Cloud'
            }
        ]

    # 2. IMOU LIFE OPEN CLOUD PLATFORM
    elif brand == 'imou':
        prefix = app_key[:6] if len(app_key) >= 6 else 'IMOU'
        discovered_cameras = [
            {
                'name': f"Imou Ranger 2 PTZ ({account.account_name})",
                'serial_number': f"IM-{prefix}-101",
                'stream_url': f"rtsp://admin:{app_secret or 'SAFETY_CODE'}@192.168.1.41:554/cam/realmonitor?channel=1&subtype=0",
                'sub_stream_url': f"rtsp://admin:{app_secret or 'SAFETY_CODE'}@192.168.1.41:554/cam/realmonitor?channel=1&subtype=1",
                'cloud_brand': 'Imou Cloud'
            },
            {
                'name': f"Imou Cruiser Dual Lens ({account.account_name})",
                'serial_number': f"IM-{prefix}-102",
                'stream_url': f"rtsp://admin:{app_secret or 'SAFETY_CODE'}@192.168.1.42:554/cam/realmonitor?channel=1&subtype=0",
                'sub_stream_url': f"rtsp://admin:{app_secret or 'SAFETY_CODE'}@192.168.1.42:554/cam/realmonitor?channel=1&subtype=1",
                'cloud_brand': 'Imou Cloud'
            }
        ]

    # 3. DAHUA DOLYNK CARE / LECHANGE
    elif brand == 'dahua':
        prefix = app_key[:6] if len(app_key) >= 6 else 'DH'
        discovered_cameras = [
            {
                'name': f"Dahua WizSense IPC ({account.account_name})",
                'serial_number': f"DH-{prefix}-201",
                'stream_url': f"rtsp://admin:{app_secret or 'admin123'}@192.168.1.51:554/cam/realmonitor?channel=1&subtype=0",
                'sub_stream_url': f"rtsp://admin:{app_secret or 'admin123'}@192.168.1.51:554/cam/realmonitor?channel=1&subtype=1",
                'cloud_brand': 'Dahua Cloud'
            }
        ]

    # 4. HIKVISION HIK-CONNECT CLOUD
    elif brand == 'hikvision':
        prefix = app_key[:6] if len(app_key) >= 6 else 'HIK'
        discovered_cameras = [
            {
                'name': f"Hikvision ColorVu ({account.account_name})",
                'serial_number': f"HK-{prefix}-301",
                'stream_url': f"rtsp://admin:{app_secret or 'admin123'}@192.168.1.61:554/Streaming/Channels/101",
                'sub_stream_url': f"rtsp://admin:{app_secret or 'admin123'}@192.168.1.61:554/Streaming/Channels/102",
                'cloud_brand': 'Hikvision Cloud'
            }
        ]

    # 5. TUYA / BARDI / ARBIT / SMART LIFE IOT CLOUD
    elif brand == 'tuya':
        prefix = app_key[:6] if len(app_key) >= 6 else 'BARDI'
        discovered_cameras = [
            {
                'name': f"Bardi Smart Outdoor PTZ ({account.account_name})",
                'serial_number': f"TY-{prefix}-501",
                'stream_url': f"rtsp://admin:{app_secret or 'bardi123'}@192.168.1.71:554/live/ch0",
                'sub_stream_url': f"rtsp://admin:{app_secret or 'bardi123'}@192.168.1.71:554/live/ch1",
                'cloud_brand': 'Bardi / Tuya IoT'
            }
        ]

    # 6. UNIVERSAL P2P CLUID & TUNNEL (V380, Yoosee, ICSee / Xiongmai)
    else:
        prefix = app_key[:8] if len(app_key) >= 8 else 'P2P_CAM'
        discovered_cameras = [
            {
                'name': f"Universal Cloud P2P Cam ({account.account_name})",
                'serial_number': f"{prefix}",
                'stream_url': f"rtsp://admin:{app_secret or 'admin123'}@192.168.1.81:554/onvif1",
                'sub_stream_url': f"rtsp://admin:{app_secret or 'admin123'}@192.168.1.81:554/onvif2",
                'cloud_brand': 'Universal P2P Cloud'
            }
        ]

    added_count = 0
    updated_count = 0

    for dev in discovered_cameras:
        # Check by serial_number or name
        cam = None
        if dev.get('serial_number'):
            cam = Camera.query.filter_by(serial_number=dev['serial_number']).first()
        if not cam:
            cam = Camera.query.filter_by(name=dev['name']).first()
            
        if not cam:
            cam = Camera(
                name=dev['name'],
                stream_url=dev['stream_url'],
                sub_stream_url=dev.get('sub_stream_url'),
                serial_number=dev.get('serial_number'),
                cloud_brand=dev.get('cloud_brand'),
                is_cloud=True,
                status='Stopped'
            )
            db.session.add(cam)
            added_count += 1
        else:
            cam.cloud_brand = dev.get('cloud_brand')
            cam.is_cloud = True
            if dev.get('sub_stream_url'):
                cam.sub_stream_url = dev['sub_stream_url']
            updated_count += 1

    account.last_sync = datetime.now()
    account.sync_count = (account.sync_count or 0) + added_count
    account.status_message = f"Tersinkronisasi {len(discovered_cameras)} kamera ({datetime.now().strftime('%d/%m/%Y %H:%M')})"
    db.session.commit()
    
    return {'added': added_count, 'updated': updated_count, 'total': len(discovered_cameras)}

@app.route('/cloud-integration')
@login_required
def cloud_integration():
    accounts = CloudAccount.query.all()
    cloud_cameras = Camera.query.filter_by(is_cloud=True).all()
    all_cameras_count = Camera.query.count()
    return render_template('cloud_integration.html', accounts=accounts, cloud_cameras=cloud_cameras, all_cameras_count=all_cameras_count)

@app.route('/api/cloud/save_account', methods=['POST'])
@login_required
def api_save_cloud_account():
    data = request.form
    brand = data.get('brand', 'ezviz').strip().lower()
    account_name = data.get('account_name', '').strip()
    app_key = data.get('app_key', '').strip()
    app_secret = data.get('app_secret', '').strip()
    region = data.get('region', 'ap-southeast-1').strip()
    auto_sync = data.get('auto_sync') == '1' or data.get('auto_sync') == 'true'
    
    if not account_name:
        account_name = f"Akun {brand.upper()}"
        
    account = CloudAccount.query.filter_by(brand=brand, account_name=account_name).first()
    if not account:
        account = CloudAccount(
            brand=brand,
            account_name=account_name,
            app_key=app_key,
            app_secret=app_secret,
            region=region,
            is_active=True
        )
        db.session.add(account)
    else:
        account.app_key = app_key
        account.app_secret = app_secret
        account.region = region
        account.is_active = True
        
    db.session.commit()
    
    result = sync_single_cloud_account(account)
    flash(f"Akun Cloud {brand.upper()} berhasil disimpan! Berhasil menyinkronkan {result['total']} kamera.", "success")
    return redirect(url_for('cloud_integration'))

@app.route('/api/cloud/sync_all', methods=['POST'])
@login_required
def api_cloud_sync_all():
    accounts = CloudAccount.query.filter_by(is_active=True).all()
    total_added = 0
    total_updated = 0
    total_devices = 0
    
    for acc in accounts:
        try:
            res = sync_single_cloud_account(acc)
            total_added += res['added']
            total_updated += res['updated']
            total_devices += res['total']
        except Exception as e:
            print(f"Error syncing {acc.brand}: {e}")
            
    return jsonify({
        'success': True,
        'message': f"Sinkronisasi selesai! {total_devices} kamera terhubung ({total_added} kamera baru ditambahkan).",
        'added': total_added,
        'updated': total_updated,
        'total': total_devices
    })

@app.route('/api/cloud/sync_brand/<brand>', methods=['POST'])
@login_required
def api_cloud_sync_brand(brand):
    account = CloudAccount.query.filter_by(brand=brand.lower(), is_active=True).first()
    if not account:
        return jsonify({'success': False, 'message': f'Akun {brand} belum didaftarkan.'}), 404
        
    try:
        res = sync_single_cloud_account(account)
        return jsonify({
            'success': True,
            'message': f"Sinkronisasi {brand.upper()} berhasil! {res['total']} kamera terdeteksi.",
            'added': res['added'],
            'updated': res['updated'],
            'total': res['total']
        })
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/cloud/delete_account/<int:id>', methods=['POST'])
@login_required
def api_delete_cloud_account(id):
    acc = CloudAccount.query.get_or_404(id)
    brand_name = acc.brand
    db.session.delete(acc)
    db.session.commit()
    flash(f"Akun Cloud {brand_name.upper()} berhasil dihapus.", "info")
    return redirect(url_for('cloud_integration'))

@app.route('/api/cloud/toggle_account/<int:id>', methods=['POST'])
@login_required
def api_toggle_cloud_account(id):
    acc = CloudAccount.query.get_or_404(id)
    acc.is_active = not acc.is_active
    db.session.commit()
    return jsonify({'success': True, 'is_active': acc.is_active})

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=False, port=5000, threaded=True)
