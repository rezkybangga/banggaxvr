import os
import click
from flask import Flask, render_template, request, redirect, url_for, Response, flash, jsonify, send_file
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from models import db, User, Camera, CameraGroup, UserGroupAccess
from engine.recorder import EngineManager
from engine.health import health, inventory as health_inventory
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

def migrate_viewer_roles():
    # Existing viewers retain read-only access without a separate mobile UI.
    User.query.filter_by(role='mobile_viewer').update({'role': 'user'})
    db.session.commit()


def migrate_camera_specs():
    from sqlalchemy import text
    alters = [
        "ALTER TABLE camera ADD COLUMN device_model VARCHAR(120)",
        "ALTER TABLE camera ADD COLUMN storage_type VARCHAR(40)",
        "ALTER TABLE camera ADD COLUMN storage_capacity VARCHAR(40)",
        "ALTER TABLE camera ADD COLUMN storage_recording BOOLEAN DEFAULT 0",
    ]
    with db.engine.connect() as conn:
        for sql in alters:
            try:
                conn.execute(text(sql))
                conn.commit()
            except Exception:
                conn.rollback()


with app.app_context():
    db.create_all()
    migrate_camera_specs()
    migrate_viewer_roles()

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
from engine.streaming import install as install_streaming
relay = install_streaming(app, engine_manager)



@app.context_processor
def inject_user():
    return dict(current_user=current_user)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard' if current_user.role == 'admin' else 'cctv_viewer'))

    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        user = User.query.filter((User.username == username) | (User.email == username)).first()
        if user and check_password_hash(user.password, password):
            login_user(user)
            return redirect(url_for('dashboard' if user.role == 'admin' else 'cctv_viewer'))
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
        

    if current_user.role not in ('admin', 'user'):
        return 'Forbidden', 403
    if current_user.role == 'user':
        allowed = {'rtc_offer', 'rtc_close', 'viewer_frames', 'cctv_viewer', 'video_feed', 'api_camera_snapshot',
                   'get_camera_status', 'logout', 'static', 'manifest', 'service_worker'}
        if request.endpoint not in allowed:
            return redirect(url_for('cctv_viewer'))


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
    serials = db.session.query(Camera.serial_number).filter(Camera.cloud_brand.like('% NVR'),
                                                           Camera.cloud_brand != 'SPC NVR')
    nvr_count = SpcRecorder.query.count() + len({sn.rsplit('-CH', 1)[0] for sn, in serials if sn})
    inventory = [dict(id=c.id, name=c.name, group=groups.get(c.group_id, 'Tanpa grup')) for c in cameras]
    return render_template('dashboard.html', cameras=cameras, inventory=inventory, nvr_count=nvr_count)


@app.get('/camera-health')
@login_required
def camera_health():
    if current_user.role != 'admin':
        return 'Forbidden', 403
    return render_template('camera_health.html')


@app.route('/cctv-viewer')
def cctv_viewer():
    allowed_ids = current_user.allowed_group_ids()
    if allowed_ids is None:
        cameras = Camera.query.all()
        groups = CameraGroup.query.all()
    elif allowed_ids:
        cameras = Camera.query.filter(Camera.group_id.in_(allowed_ids)).all()
        groups = CameraGroup.query.filter(CameraGroup.id.in_(allowed_ids)).all()
    else:
        cameras = []
        groups = []
    allowed_cam_ids = {c.id for c in cameras}
    active_cam_id = request.args.get('cam_id', type=int)
    if active_cam_id not in allowed_cam_ids:
        active_cam_id = None
    recorder_id = request.args.get('spc_id', type=int)
    recorder_ids = {
        cam_id: rec_id
        for cam_id, rec_id in db.session.query(SpcChannel.camera_id, SpcChannel.recorder_id).all()
        if cam_id in allowed_cam_ids
    }
    if recorder_id is not None and recorder_id not in recorder_ids.values():
        recorder_id = None
    return render_template('cctv_viewer.html', cameras=cameras, groups=groups, active_cam_id=active_cam_id,
                           recorder_id=recorder_id, recorder_ids=recorder_ids, rtc_enabled=bool(relay.host))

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
    UserGroupAccess.query.filter_by(group_id=id).delete()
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
        is_recording='is_recording' in request.form,
        device_model=data.get('device_model', '').strip() or None,
        storage_type=data.get('storage_type', '').strip() or None,
        storage_capacity=data.get('storage_capacity', '').strip() or None,
        storage_recording='storage_recording' in request.form
    )
    db.session.add(cam)
    db.session.commit()
    if cam.is_recording:
        engine_manager.start_camera(cam.id)
    return redirect(url_for('cameras'))

@app.route('/api/camera/delete/<int:id>', methods=['POST'])
def delete_camera(id):
    cam = Camera.query.get_or_404(id)
    health.forget(cam.id)
    relay.forget(cam.id)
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
    cam.device_model = request.form.get('device_model', '').strip() or None
    cam.storage_type = request.form.get('storage_type', '').strip() or None
    cam.storage_capacity = request.form.get('storage_capacity', '').strip() or None
    cam.storage_recording = 'storage_recording' in request.form
    db.session.commit()
    health.forget(cam.id)
    relay.forget(cam.id)
    engine_manager.restart_camera(cam.id)
    return redirect(url_for('cameras'))

@app.route('/api/cameras/status')
@app.route('/api/camera_statuses')
def get_camera_status():
    health.start(engine_manager)
    rtc = relay.active()
    readers = relay.readers()
    allowed_ids = current_user.allowed_group_ids()

    def status(id):
        state = engine_manager.get_status(id)
        if state.startswith('Live'):
            return state
        if id in rtc:
            return 'Live'
        return 'Reconnecting...' if id in readers else state

    if request.args.get('health') == '1':
        if current_user.role != 'admin':
            return 'Forbidden', 403
        return jsonify(cameras=health_inventory(status, rtc))
    if request.args.get('center') == '1' and current_user.role == 'admin':
        from engine.resources import monitor
        resources = monitor.sample(engine_manager)
        return jsonify(statuses={id: status(id) for id, in db.session.query(Camera.id)},
                       rtc=sorted(rtc), media=bool(relay.host),
                       cpu=resources['cpu'], ram=resources['ram'], ffmpeg=resources['ffmpeg'],
                       processes=len(resources['processes']))
    if request.args.get('devices') == '1':
        from engine.spc import connection_states
        cam_q = db.session.query(Camera.id)
        if allowed_ids is not None:
            cam_q = cam_q.filter(Camera.group_id.in_(allowed_ids)) if allowed_ids else cam_q.filter(False)
        return jsonify(recorders=connection_states(),
                       statuses={id: status(id) for id, in cam_q})
    if request.args.get('viewer') == '1':
        rows_q = (db.session.query(Camera.id, Camera.name, Camera.group_id, SpcChannel.recorder_id)
                  .outerjoin(SpcChannel, Camera.id == SpcChannel.camera_id))
        if allowed_ids is not None:
            rows_q = rows_q.filter(Camera.group_id.in_(allowed_ids)) if allowed_ids else rows_q.filter(False)
        rows = rows_q.order_by(Camera.id).all()
        allowed_cam_ids = {id for id, *_ in rows}
        # A slow JPEG response must not expire a visible channel's idle timer.
        watching = request.args.get('watch', '').split(',')
        if len(watching) <= 25:
            for value in watching:
                if value.isascii() and value.isdigit() and len(value) <= 10:
                    cid = int(value)
                    if allowed_ids is None or cid in allowed_cam_ids:
                        engine_manager.keep_watching(cid)
        groups_q = CameraGroup.query
        if allowed_ids is not None:
            groups_q = groups_q.filter(CameraGroup.id.in_(allowed_ids)) if allowed_ids else groups_q.filter(False)
        health_data = health.report()
        if allowed_ids is not None:
            health_data = {k: v for k, v in health_data.items() if int(k) in allowed_cam_ids}
        return jsonify(
            health=health_data,
            cameras=[dict(id=id, name=name, groupId=group, recorderId=recorder)
                     for id, name, group, recorder in rows],
            groups=[dict(id=g.id, name=g.name) for g in groups_q.all()],
            statuses={id: status(id) for id, *_ in rows})
    cam_q = db.session.query(Camera.id)
    if allowed_ids is not None:
        cam_q = cam_q.filter(Camera.group_id.in_(allowed_ids)) if allowed_ids else cam_q.filter(False)
    return jsonify({id: status(id) for id, in cam_q})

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
        group_id=group_id,
        device_model=request.form.get('device_model', '').strip() or None,
        storage_type=request.form.get('storage_type', '').strip() or 'MicroSD / MMC',
        storage_capacity=request.form.get('storage_capacity', '').strip() or None,
        storage_recording='storage_recording' in request.form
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
    device_model = request.form.get('device_model', '').strip() or None
    storage_type = request.form.get('storage_type', '').strip() or 'Harddisk (HDD)'
    storage_capacity = request.form.get('storage_capacity', '').strip() or None
    storage_recording = 'storage_recording' in request.form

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
            group_id=group_id,
            device_model=device_model,
            storage_type=storage_type,
            storage_capacity=storage_capacity,
            storage_recording=storage_recording
        )
        db.session.add(cam)
        db.session.flush()
        if first_cam_id is None:
            first_cam_id = cam.id

        if is_recording:
            engine_manager.start_camera(cam.id)

    db.session.commit()
    return redirect(url_for('cctv_viewer', cam_id=first_cam_id))

@app.route('/users', methods=['GET', 'POST'])
def users():
    if request.method == 'POST':
        role = request.form.get('role')
        if role not in ('admin', 'user'):
            return 'Peran tidak valid', 400
        new_user = User(
            username=request.form['username'],
            password=generate_password_hash(request.form['password']),
            role=role,
        )
        selected_ids = [int(x) for x in request.form.getlist('allowed_groups') if x.isdigit()]
        if role != 'admin' and selected_ids:
            new_user.allowed_groups = CameraGroup.query.filter(CameraGroup.id.in_(selected_ids)).all()
        db.session.add(new_user)
        db.session.commit()
        return redirect(url_for('users'))
    users_list = User.query.all()
    groups = CameraGroup.query.order_by(CameraGroup.name.asc()).all()
    return render_template('users.html', users=users_list, groups=groups)

@app.route('/api/user/delete/<int:id>', methods=['POST'])
def delete_user(id):
    u = User.query.get_or_404(id)
    u.allowed_groups = []
    db.session.delete(u)
    db.session.commit()
    return redirect(url_for('users'))

@app.route('/api/user/edit/<int:id>', methods=['POST'])
def edit_user(id):
    role = request.form.get('role')
    if role not in ('admin', 'user'):
        return 'Peran tidak valid', 400
    u = User.query.get_or_404(id)
    u.username = request.form['username']
    if request.form.get('password'):
        u.password = generate_password_hash(request.form['password'])
    u.role = role
    selected_ids = [int(x) for x in request.form.getlist('allowed_groups') if x.isdigit()]
    if u.role == 'admin':
        u.allowed_groups = []
    else:
        u.allowed_groups = CameraGroup.query.filter(CameraGroup.id.in_(selected_ids)).all() if selected_ids else []
    db.session.commit()
    return redirect(url_for('users'))

@app.route('/api/stop_all_recording', methods=['POST'])
def stop_all_recording():
    cameras = Camera.query.all()
    for c in cameras:
        c.is_recording = False
    db.session.commit()
    
    # Restart streams to release recording lock
    for c in cameras:
        engine_manager.restart_camera(c.id)
        
    return redirect(url_for('cameras'))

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


@app.get('/api/viewer/frames')
@login_required
def viewer_frames():
    # One short response per wall refresh, with a byte index for each JPEG.
    from engine.recorder import TEMP_DIR
    raw = request.args.get('ids', '').split(',')
    if len(raw) > 25 or any(not v.isascii() or not v.isdigit() or len(v) > 10 for v in raw):
        return 'Invalid camera list', 400
    ids = set(map(int, raw))
    cams = Camera.query.filter(Camera.id.in_(ids)).all()
    rows = [(c.id,) for c in cams if current_user.can_access_camera(c)]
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
    cam = Camera.query.get_or_404(camera_id)
    if not current_user.can_access_camera(cam):
        return ('', 403)
    return Response(engine_manager.generate_frames(camera_id), mimetype='multipart/x-mixed-replace; boundary=frame')

@app.route('/api/camera_snapshot/<int:camera_id>')
def api_camera_snapshot(camera_id):
    cam = Camera.query.get(camera_id)
    if not current_user.can_access_camera(cam):
        return ('', 403)
    from engine.recorder import TEMP_DIR
    jpg_path = os.path.join(TEMP_DIR, f'cam_{camera_id}.jpg')
    if os.path.exists(jpg_path) and os.path.getsize(jpg_path) > 1000:
        resp = send_file(jpg_path, mimetype='image/jpeg', max_age=0, conditional=False)
    else:
        resp = Response(engine_manager.fallback_frame, mimetype='image/jpeg')
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    resp.headers['Pragma'] = 'no-cache'
    resp.headers['Expires'] = '0'
    return resp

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

@app.get('/api/camera/<int:camera_id>/diagnose')
@login_required
def diagnose_camera(camera_id):
    if current_user.role != 'admin':
        return 'Forbidden', 403
    import shutil
    import socket
    import subprocess
    from urllib.parse import urlparse
    import requests

    cam = Camera.query.get_or_404(camera_id)
    parsed = urlparse(cam.stream_url or '')
    sub_parsed = urlparse(cam.sub_stream_url or '') if cam.sub_stream_url else None
    host = parsed.hostname
    port = parsed.port or 554
    user = parsed.username
    pwd = parsed.password
    sub_pwd = sub_parsed.password if sub_parsed else None
    path = parsed.path + (('?' + parsed.query) if parsed.query else '')

    def scrub(val):
        s = '' if val is None else str(val)
        for secret in (pwd, sub_pwd):
            if secret:
                s = s.replace(secret, '***')
        return s

    tcp = {}
    if host:
        check_ports = []
        for p in (port, 80, 8000, 37777):
            if p not in check_ports:
                check_ports.append(p)
        for p in check_ports:
            try:
                with socket.create_connection((host, p), timeout=3):
                    tcp[str(p)] = 'open'
            except Exception as exc:
                tcp[str(p)] = scrub(f'{type(exc).__name__}: {exc}')

    ffmpeg_bin = shutil.which('ffmpeg')
    if not ffmpeg_bin:
        cand = os.path.join(app.root_path, 'bin', 'ffmpeg.exe' if os.name == 'nt' else 'ffmpeg')
        ffmpeg_bin = cand if os.path.isfile(cand) else None

    ffmpeg_results = {}
    if host and tcp.get(str(port)) == 'open':
        if not ffmpeg_bin:
            ffmpeg_results['error'] = 'ffmpeg binary not found'
        else:
            for label, target_url in (('main', cam.stream_url), ('sub', cam.sub_stream_url)):
                if not target_url:
                    continue
                cmd = [
                    ffmpeg_bin, '-v', 'error',
                    '-rtsp_transport', 'tcp',
                    '-timeout', '5000000',
                    '-i', target_url,
                    '-t', '1', '-f', 'null', '-'
                ]
                try:
                    res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
                    ffmpeg_results[label] = {
                        'returncode': res.returncode,
                        'stderr': scrub(res.stderr.strip()),
                        'stdout': scrub(res.stdout.strip())
                    }
                except subprocess.TimeoutExpired as exc:
                    ffmpeg_results[label] = {
                        'error': 'TimeoutExpired (10s)',
                        'stderr': scrub((exc.stderr or b'').decode('utf-8', 'replace') if isinstance(exc.stderr, bytes) else (exc.stderr or ''))
                    }
                except Exception as exc:
                    ffmpeg_results[label] = {'error': scrub(f'{type(exc).__name__}: {exc}')}

    onvif_http = None
    if host and tcp.get('80') == 'open':
        try:
            r = requests.post(
                f'http://{host}:80/onvif/device_service',
                data=b'',
                headers={'Content-Type': 'application/soap+xml; charset=utf-8'},
                timeout=3
            )
            onvif_http = {'status_code': r.status_code, 'body': scrub(r.text[:400])}
        except Exception as exc:
            onvif_http = {'error': scrub(f'{type(exc).__name__}: {exc}')}

    return jsonify({
        'camera_id': cam.id,
        'name': cam.name,
        'host': host,
        'port': port,
        'user': user,
        'has_password': bool(pwd),
        'path': scrub(path),
        'stream_url': scrub(cam.stream_url),
        'sub_stream_url': scrub(cam.sub_stream_url),
        'tcp': tcp,
        'ffmpeg_bin': ffmpeg_bin,
        'ffmpeg': ffmpeg_results,
        'onvif_http': onvif_http
    })

# ==============================================================================
if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=False, port=5000, threaded=True)
