from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin

db = SQLAlchemy()

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), default='user')
    email = db.Column(db.String(100), nullable=True)

class CameraGroup(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text)

class FloorPlan(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    image_path = db.Column(db.String(255), nullable=False)

class Camera(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    stream_url = db.Column(db.String(255), nullable=False)
    sub_stream_url = db.Column(db.String(255), nullable=True)
    onvif_ip = db.Column(db.String(50), nullable=True)
    onvif_user = db.Column(db.String(50), nullable=True)
    onvif_pass = db.Column(db.String(50), nullable=True)
    is_ptz_enabled = db.Column(db.Boolean, default=False)
    is_recording = db.Column(db.Boolean, default=False)
    status = db.Column(db.String(20), default='Stopped')
    group_id = db.Column(db.Integer, db.ForeignKey('camera_group.id'), nullable=True)
    serial_number = db.Column(db.String(100), nullable=True)
    cloud_brand = db.Column(db.String(50), nullable=True) # 'ezviz', 'imou', 'dahua', 'hikvision', 'tuya', 'p2p'
    is_cloud = db.Column(db.Boolean, default=False)

class IncidentLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    camera_id = db.Column(db.Integer, db.ForeignKey('camera.id'), nullable=False)
    event_type = db.Column(db.String(50))
    snapshot_path = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, server_default=db.func.now())

class SystemSetting(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(50), unique=True, nullable=False)
    value = db.Column(db.Text)

    @classmethod
    def get(cls, key, default=None):
        setting = cls.query.filter_by(key=key).first()
        return setting.value if setting else default

    @classmethod
    def set(cls, key, value):
        setting = cls.query.filter_by(key=key).first()
        if setting:
            setting.value = value
        else:
            db.session.add(cls(key=key, value=value))
        db.session.commit()

class CloudAccount(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    brand = db.Column(db.String(50), nullable=False) # 'ezviz', 'imou', 'dahua', 'hikvision', 'tuya', 'p2p'
    account_name = db.Column(db.String(100), nullable=False)
    app_key = db.Column(db.String(255), nullable=True) # or client_id / AccessId / CloudUID
    app_secret = db.Column(db.String(255), nullable=True) # or client_secret / AccessSecret / VerificationCode
    region = db.Column(db.String(50), default='ap-southeast-1') # or global / indonesia
    is_active = db.Column(db.Boolean, default=True)
    last_sync = db.Column(db.DateTime, nullable=True)
    sync_count = db.Column(db.Integer, default=0)
    status_message = db.Column(db.String(255), default='Siap Sinkronisasi')


class SpcRecorder(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    fingerprint = db.Column(db.String(64), unique=True, nullable=False)
    name = db.Column(db.String(85), nullable=False)
    cloud_hint = db.Column(db.String(12), nullable=False)
    credentials = db.Column(db.LargeBinary, nullable=False)
    mode = db.Column(db.String(12), nullable=False)
    channel_count = db.Column(db.Integer, nullable=False)
    channels = db.relationship('SpcChannel', back_populates='recorder')


class SpcChannel(db.Model):
    camera_id = db.Column(db.Integer, db.ForeignKey('camera.id'), primary_key=True)
    recorder_id = db.Column(db.Integer, db.ForeignKey('spc_recorder.id'), nullable=False)
    position = db.Column(db.Integer, nullable=False)
    recorder = db.relationship('SpcRecorder', back_populates='channels')
    __table_args__ = (db.UniqueConstraint('recorder_id', 'position'),)
