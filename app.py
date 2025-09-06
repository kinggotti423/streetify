import os, base64, datetime
from functools import wraps
from flask import Flask, render_template, redirect, url_for, request, flash, send_from_directory, abort, jsonify
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, login_user, logout_user, login_required, current_user, UserMixin
from flask_socketio import SocketIO, join_room, emit
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

# ===== Config =====
app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY','streetify-secret')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL','sqlite:///streetify.db').replace('postgres://','postgresql://')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = os.path.join('static','uploads')
app.config['ALLOWED_AUDIO'] = {'mp3','wav','flac','m4a'}
app.config['ALLOWED_IMG'] = {'png','jpg','jpeg','webp'}
app.config['MAX_CONTENT_LENGTH'] = 64 * 1024 * 1024  # 64MB

db = SQLAlchemy(app)
socketio = SocketIO(app, async_mode='eventlet', cors_allowed_origins="*")

login_manager = LoginManager(app)
login_manager.login_view = 'login'

# ===== Helpers =====
def allowed(filename, exts):
    return '.' in filename and filename.rsplit('.',1)[1].lower() in exts

def save_file(file, subfolder):
    if not file: return None
    filename = secure_filename(file.filename)
    if not filename: return None
    target_dir = os.path.join(app.config['UPLOAD_FOLDER'], subfolder)
    os.makedirs(target_dir, exist_ok=True)
    ext = os.path.splitext(filename)[1].lower()
    final = f"{datetime.datetime.utcnow().strftime('%Y%m%d%H%M%S%f')}{ext}"
    path = os.path.join(target_dir, final)
    file.save(path)
    return os.path.join('static','uploads',subfolder,final)

def dm_room(a,b): return "dm_" + "_".join(sorted([str(a),str(b)]))
def user_room(uid): return f"user_{uid}"

def notify(uid:int, text:str, link:str|None=None):
    n = Notification(user_id=uid, text=text, link=link)
    db.session.add(n); db.session.commit()
    socketio.emit('notify', {'text': text, 'link': link}, room=user_room(uid))

# ===== Models =====
class Block(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    blocker_id = db.Column(db.Integer, db.ForeignKey('user.id'), index=True)
    blocked_id = db.Column(db.Integer, index=True)

class Follow(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    follower_id = db.Column(db.Integer, db.ForeignKey('user.id'), index=True)
    followee_id = db.Column(db.Integer, index=True)
    created_at = db.Column(db.DateTime, default=datetime.datetime.utcnow)

class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    pw_hash = db.Column(db.String(200), nullable=False)
    role = db.Column(db.String(20), default='normal') # normal/premium/artist
    bio = db.Column(db.String(300), default='')
    avatar = db.Column(db.String(200), default='')
    created_at = db.Column(db.DateTime, default=datetime.datetime.utcnow)
    def is_blocking(self, other_id): 
        return Block.query.filter_by(blocker_id=self.id, blocked_id=other_id).first() is not None

class Song(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(140), nullable=False, index=True)
    file_path = db.Column(db.String(200), nullable=False)
    cover_path = db.Column(db.String(200), default='')
    artist_id = db.Column(db.Integer, db.ForeignKey('user.id'), index=True)
    plays = db.Column(db.Integer, default=0)
    likes = db.relationship('SongLike', backref='song', cascade="all, delete-orphan")

class SongLike(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, index=True)
    song_id = db.Column(db.Integer, db.ForeignKey('song.id'), index=True)
    __table_args__ = (db.UniqueConstraint('user_id','song_id', name='uniq_song_like'),)

class Album(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(140), nullable=False)
    cover_path = db.Column(db.String(200), default='')
    artist_id = db.Column(db.Integer, db.ForeignKey('user.id'))

class AlbumSong(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    album_id = db.Column(db.Integer, db.ForeignKey('album.id'))
    song_id = db.Column(db.Integer, db.ForeignKey('song.id'))

class Playlist(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(140), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    is_public = db.Column(db.Boolean, default=True)

class PlaylistSong(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    playlist_id = db.Column(db.Integer, db.ForeignKey('playlist.id'))
    song_id = db.Column(db.Integer, db.ForeignKey('song.id'))
    __table_args__ = (db.UniqueConstraint('playlist_id','song_id', name='uniq_pl_song'),)

class Post(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), index=True)
    content = db.Column(db.String(500))
    image_path = db.Column(db.String(200))
    is_public = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.datetime.utcnow)
    likes = db.relationship('PostLike', backref='post', cascade="all, delete-orphan")
    comments = db.relationship('Comment', backref='post', cascade="all, delete-orphan")

class PostLike(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, index=True)
    post_id = db.Column(db.Integer, db.ForeignKey('post.id'), index=True)
    __table_args__ = (db.UniqueConstraint('user_id','post_id', name='uniq_post_like'),)

class Comment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer)
    post_id = db.Column(db.Integer, db.ForeignKey('post.id'))
    text = db.Column(db.String(400))
    created_at = db.Column(db.DateTime, default=datetime.datetime.utcnow)

class Message(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    sender_id = db.Column(db.Integer, index=True)
    receiver_id = db.Column(db.Integer, index=True)
    text = db.Column(db.String(800))
    created_at = db.Column(db.DateTime, default=datetime.datetime.utcnow)

class Notification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, index=True)   # recipient
    text = db.Column(db.String(300))
    link = db.Column(db.String(200))
    is_read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.datetime.utcnow)

# ===== Login loader =====
@login_manager.user_loader
def load_user(uid): return db.session.get(User, int(uid))

# ===== Decorators =====
def ensure_not_blocked(f):
    @wraps(f)
    def wrap(*args, **kwargs):
        target_id = kwargs.get('user_id') or kwargs.get('uid')
        if target_id and current_user.is_authenticated:
            if current_user.is_blocking(target_id): abort(403)
            target = db.session.get(User, target_id)
            if target and target.is_blocking(current_user.id): abort(403)
        return f(*args, **kwargs)
    return wrap

# ===== Auth =====
@app.route('/register', methods=['GET','POST'])
def register():
    if request.method == 'POST':
        u = (request.form.get('username') or '').strip()
        p = request.form.get('password') or ''
        role = request.form.get('role','normal')
        if not u or not p:
            flash('กรอกชื่อผู้ใช้และรหัสผ่าน','danger'); return redirect(url_for('register'))
        if User.query.filter_by(username=u).first():
            flash('ชื่อผู้ใช้นี้ถูกใช้แล้ว','danger'); return redirect(url_for('register'))
        user = User(username=u, pw_hash=generate_password_hash(p), role=role)
        db.session.add(user); db.session.commit()
        flash('สมัครสมาชิกสำเร็จ! กรุณาล็อกอิน','success'); return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/login', methods=['GET','POST'])
def login():
    if request.method == 'POST':
        u = (request.form.get('username') or '').strip()
        p = request.form.get('password') or ''
        user = User.query.filter_by(username=u).first()
        if user and check_password_hash(user.pw_hash, p):
            login_user(user); flash('เข้าสู่ระบบสำเร็จ','success'); return redirect(url_for('index'))
        flash('ข้อมูลไม่ถูกต้อง','danger')
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user(); flash('ออกจากระบบแล้ว','info'); return redirect(url_for('index'))

# ===== Premium (Fake code) =====
@app.route('/premium', methods=['GET','POST'])
@login_required
def premium():
    if request.method == 'POST':
        code = (request.form.get('code') or '').strip().upper()
        if code in {'GOLD-9999','STREET-PRO','PREM-2025'}:
            current_user.role = 'premium'; db.session.commit()
            flash('อัปเกรดเป็น Premium แล้ว!','success')
        else: flash('โค้ดไม่ถูกต้อง','danger')
        return redirect(url_for('premium'))
    return render_template('premium.html')

# ===== Profile (ฉบับส่องโปรไฟล์) =====
@app.route('/profile', methods=['GET','POST'])
@login_required
def profile():
    if request.method == 'POST':
        current_user.bio = (request.form.get('bio') or '')[:300]
        if 'avatar' in request.files and request.files['avatar'].filename:
            f = request.files['avatar']
            if allowed(f.filename, app.config['ALLOWED_IMG']):
                path = save_file(f, 'avatars')
                if path: current_user.avatar = path
            else: flash('อัปโหลดรูปเฉพาะ png/jpg/jpeg/webp','danger')
        db.session.commit(); flash('อัปเดตโปรไฟล์แล้ว','success'); return redirect(url_for('profile'))
    my_playlists = Playlist.query.filter_by(user_id=current_user.id).all()
    my_songs = Song.query.filter_by(artist_id=current_user.id).all()
    return render_template('profile.html', owner=current_user, my_playlists=my_playlists, my_songs=my_songs)

@app.route('/u/<username>')
@login_required
def view_user(username):
    user = User.query.filter_by(username=username).first_or_404()
    songs = Song.query.filter_by(artist_id=user.id).all()
    is_me = (current_user.id == user.id)
    following = Follow.query.filter_by(follower_id=current_user.id, followee_id=user.id).first() is not None
    return render_template('user_profile.html', user=user, songs=songs, is_me=is_me, following=following)

# ===== Follow / Block =====
@app.route('/follow/<int:user_id>', methods=['POST'])
@login_required
def follow_toggle(user_id):
    if user_id == current_user.id: return redirect(request.referrer or url_for('index'))
    ex = Follow.query.filter_by(follower_id=current_user.id, followee_id=user_id).first()
    if ex: db.session.delete(ex); db.session.commit()
    else:
        db.session.add(Follow(follower_id=current_user.id, followee_id=user_id)); db.session.commit()
        notify(user_id, f"@{current_user.username} ติดตามคุณแล้ว", url_for('view_user', username=current_user.username))
    return redirect(request.referrer or url_for('index'))

@app.route('/block/<int:user_id>', methods=['POST'])
@login_required
def block_user(user_id):
    if user_id != current_user.id and not current_user.is_blocking(user_id):
        db.session.add(Block(blocker_id=current_user.id, blocked_id=user_id)); db.session.commit()
    return redirect(request.referrer or url_for('index'))

@app.route('/unblock/<int:user_id>', methods=['POST'])
@login_required
def unblock_user(user_id):
    b = Block.query.filter_by(blocker_id=current_user.id, blocked_id=user_id).first()
    if b: db.session.delete(b); db.session.commit()
    return redirect(request.referrer or url_for('index'))

def followers_of(uid:int):
    return [f.follower_id for f in Follow.query.filter_by(followee_id=uid).all()]

# ===== Music =====
@app.route('/upload_song', methods=['POST'])
@login_required
def upload_song():
    if current_user.role not in ('artist','premium'):
        flash('เฉพาะศิลปินหรือพรีเมียมเท่านั้น','danger'); return redirect(url_for('profile'))
    title = (request.form.get('title') or '').strip()
    audio = request.files.get('audio'); cover = request.files.get('cover')
    if not title or not audio:
        flash('กรอกชื่อเพลงและเลือกไฟล์เพลง','danger'); return redirect(url_for('profile'))
    if not allowed(audio.filename, app.config['ALLOWED_AUDIO']):
        flash('รองรับไฟล์ mp3/wav/flac/m4a','danger'); return redirect(url_for('profile'))
    file_path = save_file(audio, 'songs'); cover_path = ''
    if cover and cover.filename and allowed(cover.filename, app.config['ALLOWED_IMG']):
        cover_path = save_file(cover, 'covers')
    s = Song(title=title, file_path=file_path, cover_path=cover_path, artist_id=current_user.id)
    db.session.add(s); db.session.commit()
    for fid in followers_of(current_user.id):
        notify(fid, f"@{current_user.username} ปล่อยเพลงใหม่: {title}", url_for('index'))
    flash('อัปโหลดเพลงสำเร็จ','success'); return redirect(url_for('profile'))

@app.route('/like_song/<int:song_id>', methods=['POST'])
@login_required
def like_song(song_id):
    s = db.session.get(Song, song_id) or abort(404)
    ex = SongLike.query.filter_by(user_id=current_user.id, song_id=song_id).first()
    if ex: db.session.delete(ex)
    else:
        db.session.add(SongLike(user_id=current_user.id, song_id=song_id))
        if s.artist_id != current_user.id:
            notify(s.artist_id, f"@{current_user.username} ถูกใจเพลงของคุณ: {s.title}", url_for('index'))
    db.session.commit()
    return redirect(request.referrer or url_for('index'))

@app.route('/play/<int:song_id>')
def play(song_id):
    s = db.session.get(Song, song_id) or abort(404)
    s.plays = (s.plays or 0) + 1; db.session.commit()
    folder, filename = os.path.split(s.file_path)
    return send_from_directory(folder, filename)

# ===== Albums / Playlists =====
@app.route('/album/create', methods=['POST'])
@login_required
def album_create():
    if current_user.role != 'artist':
        flash('เฉพาะศิลปินเท่านั้น','danger'); return redirect(url_for('profile'))
    title = (request.form.get('title') or '').strip()
    if not title: flash('กรอกชื่ออัลบั้ม','danger'); return redirect(url_for('profile'))
    cover = request.files.get('cover'); cover_path = ''
    if cover and cover.filename and allowed(cover.filename, app.config['ALLOWED_IMG']):
        cover_path = save_file(cover, 'albums')
    a = Album(title=title, cover_path=cover_path, artist_id=current_user.id)
    db.session.add(a); db.session.commit()
    flash('สร้างอัลบั้มแล้ว','success'); return redirect(url_for('profile'))

@app.route('/playlist/create', methods=['POST'])
@login_required
def playlist_create():
    name = (request.form.get('name') or '').strip()
    is_public = (request.form.get('is_public') == 'on')
    if not name: return redirect(url_for('profile'))
    p = Playlist(name=name, user_id=current_user.id, is_public=is_public)
    db.session.add(p); db.session.commit(); flash('สร้างเพลย์ลิสต์แล้ว','success'); return redirect(url_for('profile'))

@app.route('/playlist/add', methods=['POST'])
@login_required
def playlist_add():
    pid = int(request.form.get('playlist_id')); sid = int(request.form.get('song_id'))
    p = db.session.get(Playlist, pid); s = db.session.get(Song, sid)
    if not p or not s or p.user_id != current_user.id:
        flash('ไม่ถูกต้อง','danger'); return redirect(url_for('profile'))
    db.session.add(PlaylistSong(playlist_id=pid, song_id=sid)); db.session.commit()
    flash('เพิ่มเพลงเข้าเพลย์ลิสต์แล้ว','success'); return redirect(url_for('profile'))

@app.route('/playlist/delete/<int:pid>', methods=['POST'])
@login_required
def playlist_delete(pid):
    p = db.session.get(Playlist, pid)
    if p and p.user_id == current_user.id:
        PlaylistSong.query.filter_by(playlist_id=pid).delete()
        db.session.delete(p); db.session.commit()
        flash('ลบเพลย์ลิสต์แล้ว','info')
    return redirect(url_for('profile'))

# ===== Community =====
@app.route('/community', methods=['GET','POST'])
@login_required
def community():
    if request.method == 'POST':
        content = (request.form.get('content') or '')[:500]
        visibility = request.form.get('visibility','public')
        img = request.files.get('image'); img_path = None
        if img and img.filename and allowed(img.filename, app.config['ALLOWED_IMG']):
            img_path = save_file(img,'covers')
        post = Post(user_id=current_user.id, content=content, image_path=img_path, is_public=(visibility=='public'))
        db.session.add(post); db.session.commit()
        for fid in followers_of(current_user.id):
            notify(fid, f"@{current_user.username} โพสต์ใหม่", url_for('community'))
        flash('โพสต์แล้ว','success'); return redirect(url_for('community'))

    blocked_ids = {b.blocked_id for b in Block.query.filter_by(blocker_id=current_user.id).all()}
    q = Post.query.order_by(Post.created_at.desc()).all()
    feed = [p for p in q if (p.user_id not in blocked_ids and (p.is_public or p.user_id==current_user.id))]
    users = {u.id: u for u in User.query.all()}
    return render_template('community.html', posts=feed, users=users)

@app.route('/post/like/<int:post_id>', methods=['POST'])
@login_required
def post_like(post_id):
    p = db.session.get(Post, post_id) or abort(404)
    ex = PostLike.query.filter_by(user_id=current_user.id, post_id=post_id).first()
    if ex: db.session.delete(ex)
    else:
        db.session.add(PostLike(user_id=current_user.id, post_id=post_id))
        if p.user_id != current_user.id:
            notify(p.user_id, f"@{current_user.username} ถูกใจโพสต์ของคุณ", url_for('community'))
    db.session.commit(); return redirect(url_for('community'))

@app.route('/post/comment/<int:post_id>', methods=['POST'])
@login_required
def post_comment(post_id):
    p = db.session.get(Post, post_id) or abort(404)
    text = (request.form.get('text') or '')[:400]
    if text:
        db.session.add(Comment(user_id=current_user.id, post_id=p.id, text=text)); db.session.commit()
        if p.user_id != current_user.id:
            notify(p.user_id, f"@{current_user.username} คอมเมนต์โพสต์ของคุณ", url_for('community'))
    return redirect(url_for('community'))

@app.route('/post/delete/<int:post_id>', methods=['POST'])
@login_required
def post_delete(post_id):
    p = db.session.get(Post, post_id) or abort(404)
    if p.user_id != current_user.id: abort(403)
    Comment.query.filter_by(post_id=p.id).delete()
    PostLike.query.filter_by(post_id=p.id).delete()
    db.session.delete(p); db.session.commit(); flash('ลบโพสต์แล้ว','info')
    return redirect(url_for('community'))

# ===== Discover / Search =====
@app.route('/discover')
@login_required
def discover():
    q = (request.args.get('q') or '').strip()
    users = []; songs = []
    if q:
        users = User.query.filter(User.username.ilike(f"%{q}%")).all()
        songs = Song.query.filter(Song.title.ilike(f"%{q}%")).all()
    else:
        songs = Song.query.order_by(Song.plays.desc()).limit(24).all()
        users = User.query.order_by(User.created_at.desc()).limit(12).all()
    liked_song_ids = {sl.song_id for sl in SongLike.query.filter_by(user_id=current_user.id).all()}
    following_ids = {f.followee_id for f in Follow.query.filter_by(follower_id=current_user.id).all()}
    return render_template('discover.html', q=q, users=users, songs=songs,
                           liked_song_ids=liked_song_ids, following_ids=following_ids)

# ===== Notifications =====
@app.route('/notifications')
@login_required
def notifications():
    items = Notification.query.filter_by(user_id=current_user.id).order_by(Notification.created_at.desc()).all()
    return render_template('notifications.html', items=items)

@app.route('/notifications/read_all', methods=['POST'])
@login_required
def notifications_read_all():
    Notification.query.filter_by(user_id=current_user.id, is_read=False).update({'is_read': True})
    db.session.commit(); return redirect(url_for('notifications'))

@app.route('/api/notifications/unread_count')
@login_required
def api_unread_count():
    c = Notification.query.filter_by(user_id=current_user.id, is_read=False).count()
    return jsonify({'count': c})

# ===== DM Chat (Socket.IO) =====
@app.route('/chat')
@login_required
def chat_list():
    users = User.query.filter(User.id != current_user.id).all()
    return render_template('chat.html', users=users)

@app.route('/chat/<int:user_id>')
@login_required
@ensure_not_blocked
def chat_room(user_id):
    other = db.session.get(User, user_id) or abort(404)
    msgs = Message.query.filter(
        db.or_(
            db.and_(Message.sender_id==current_user.id, Message.receiver_id==other.id),
            db.and_(Message.sender_id==other.id, Message.receiver_id==current_user.id)
        )
    ).order_by(Message.created_at.asc()).limit(200).all()
    return render_template('chat.html', users=[], other=other, messages=msgs)

@socketio.on('join')
def on_join(data):
    uid = str(data.get('uid')); to = str(data.get('to'))
    join_room(dm_room(uid,to))
    emit('joined', {'room': dm_room(uid,to)})

@socketio.on('join_user')
def on_join_user(data):
    uid = str(data.get('uid'))
    join_room(user_room(uid))
    emit('joined_user', {'room': user_room(uid)})

@socketio.on('send')
def on_send(data):
    sender = int(data['sender']); receiver = int(data['receiver'])
    text = (data.get('text') or '')[:800]
    s = db.session.get(User, sender); r = db.session.get(User, receiver)
    if not s or not r: return
    if s.is_blocking(receiver) or r.is_blocking(sender): return
    m = Message(sender_id=sender, receiver_id=receiver, text=text)
    db.session.add(m); db.session.commit()
    emit('recv', {'sender': sender, 'receiver': receiver, 'text': text,
                  'ts': m.created_at.strftime('%H:%M')}, room=dm_room(sender,receiver))
    if receiver != sender:
        notify(receiver, f"ข้อความใหม่จาก @{s.username}", url_for('chat_room', user_id=sender))

# ===== Home =====
@app.route('/')
def index():
    songs = Song.query.order_by(Song.plays.desc()).limit(18).all()
    users = {u.id: u for u in User.query.all()}
    liked_song_ids = []
    if current_user.is_authenticated:
        liked_song_ids = [sl.song_id for sl in SongLike.query.filter_by(user_id=current_user.id).all()]
    return render_template('index.html', songs=songs, users=users, liked_song_ids=set(liked_song_ids))

# ===== Seed helpers (ใช้ใน migrate.py) =====
def write_seed_files():
    mp3_b64 = b'/+MYxAAAAANIAAAAAExBTUUzLjk5uAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA'
    jpg_b64 = b'/9j/4AAQSkZJRgABAQEAYABgAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////2wBDAf//////////////////////////////////////////////////////////////////////////////////////wAARCAAQABADASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAX/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oADAMBAAIQAxAAAAF4AP/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAQUC/8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/aAAgBAwEBPwH/xAAUEQEAAAAAAAAAAAAAAAAAAAAQ/9oACAECAQE/AY//2Q=='
    os.makedirs(os.path.join('static','uploads','songs'), exist_ok=True)
    os.makedirs(os.path.join('static','uploads','covers'), exist_ok=True)
    with open(os.path.join('static','uploads','songs','sample.mp3'),'wb') as f: f.write(base64.b64decode(mp3_b64))
    with open(os.path.join('static','uploads','covers','song_cover.jpg'),'wb') as f: f.write(base64.b64decode(jpg_b64))

def seed_data():
    if User.query.first(): return
    artist = User(username='artist', pw_hash=generate_password_hash('123456'), role='artist', bio='Underground beat maker')
    premium = User(username='premium', pw_hash=generate_password_hash('123456'), role='premium', bio='OG listener')
    user = User(username='user', pw_hash=generate_password_hash('123456'), role='normal', bio='street fan')
    db.session.add_all([artist,premium,user]); db.session.commit()
    # follow
    db.session.add(Follow(follower_id=premium.id, followee_id=artist.id))
    db.session.add(Follow(follower_id=user.id, followee_id=artist.id))
    # song
    s = Song(title='Street Intro', file_path='static/uploads/songs/sample.mp3',
             cover_path='static/uploads/covers/song_cover.jpg', artist_id=artist.id, plays=7)
    db.session.add(s); db.session.commit()
    # post
    post = Post(user_id=artist.id, content='First drop!', image_path='static/uploads/covers/song_cover.jpg', is_public=True)
    db.session.add(post); db.session.commit()

if __name__ == "__main__":
    with app.app_context():
        db.create_all(); write_seed_files(); seed_data()
    socketio.run(app, host="0.0.0.0", port=int(os.getenv("PORT", 5000)), debug=False)
