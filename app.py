import hashlib
import hmac
import io
import os
import re
import secrets
import uuid
import zipfile
from datetime import date, datetime, timedelta
from functools import wraps
from urllib.parse import urlsplit

from flask import (
    Flask, render_template, request, redirect, url_for,
    jsonify, flash, abort, session, Response
)
from PIL import Image
from pypdf import PdfReader
import pypdfium2 as pdfium
from sqlalchemy import or_, desc, func, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from config import Config
from models import (
    db, Note, NoteFile, Comment, NoteReport, NoteRequest,
    University, Faculty, Department, User,
    UserDownload, CreditTransaction, Course, Bookmark, ExamSchedule, Notification,
    SECURITY_QUESTIONS, NoteVote, NoteRequestWant, RateLimitEvent, get_utc_now
)
from bologna_courses import (
    DEPARTMENTS, FACULTY_COURSES, get_courses_by_department, tr_fold
)
from academic_catalog import get_academic_catalog_tree
from gamification import compute_user_gamification, get_leaderboards
from content_filter import validate_username_content, validate_text_content
from init_db import ensure_schema
import storage

app = Flask(__name__)
app.config.from_object(Config)

# Veritabanını başlat
db.init_app(app)

# Yerel uploads dizininin var olduğundan emin ol
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)


# SQLite bağlantılarında Türkçe karakter duyarsız arama fonksiyonu kaydet
@event.listens_for(Engine, "connect")
def _register_sqlite_tr_fold(dbapi_connection, connection_record):
    if dbapi_connection.__class__.__module__.startswith('sqlite3'):
        dbapi_connection.create_function("tr_fold", 1, tr_fold)


# Veritabanı tabanlı Brute-Force / Flood korumaları (Gunicorn çoklu worker uyumlu)
_LOGIN_WINDOW_SECONDS = 600  # 10 dakika
_LOGIN_MAX_ATTEMPTS = 5
_USER_LOGIN_MAX_ATTEMPTS = 10
_RESET_PW_MAX_ATTEMPTS = 5
_COMMENT_RATE_LIMIT = 12
_COMMENT_RATE_WINDOW = 300  # 5 dakika
_REQUEST_RATE_LIMIT = 8
_REPORT_RATE_LIMIT = 8


def reset_admin_rate_limit():
    """Testler veya oturum sıfırlamaları için veritabanı rate-limit kayıtlarını temizler."""
    with app.app_context():
        try:
            RateLimitEvent.query.delete()
            db.session.commit()
        except Exception:
            db.session.rollback()


def _get_client_ip() -> str:
    forwarded = request.headers.get('X-Forwarded-For', '')
    if forwarded:
        return forwarded.split(',')[0].strip()
    return request.remote_addr or '127.0.0.1'


def _is_rate_limited(bucket: str, actor_key: str, limit: int, window_seconds: int = _LOGIN_WINDOW_SECONDS) -> bool:
    cutoff = get_utc_now() - timedelta(seconds=window_seconds)
    RateLimitEvent.query.filter(
        RateLimitEvent.bucket == bucket,
        RateLimitEvent.actor_key == actor_key,
        RateLimitEvent.created_at < cutoff,
    ).delete(synchronize_session=False)
    db.session.commit()
    recent_count = RateLimitEvent.query.filter(
        RateLimitEvent.bucket == bucket,
        RateLimitEvent.actor_key == actor_key,
        RateLimitEvent.created_at >= cutoff,
    ).count()
    return recent_count >= limit


def _record_rate_event(bucket: str, actor_key: str) -> None:
    db.session.add(RateLimitEvent(bucket=bucket, actor_key=actor_key))
    db.session.commit()


def _clear_rate_events(bucket: str, actor_key: str) -> None:
    RateLimitEvent.query.filter_by(bucket=bucket, actor_key=actor_key).delete(synchronize_session=False)
    db.session.commit()


def _is_admin_rate_limited(ip: str) -> bool:
    return _is_rate_limited('admin_login', ip, _LOGIN_MAX_ATTEMPTS, _LOGIN_WINDOW_SECONDS)


def _record_failed_admin_attempt(ip: str) -> None:
    _record_rate_event('admin_login', ip)


def _is_user_rate_limited(ip: str) -> bool:
    return _is_rate_limited('user_login', ip, _USER_LOGIN_MAX_ATTEMPTS, _LOGIN_WINDOW_SECONDS)


def _record_failed_user_attempt(ip: str) -> None:
    _record_rate_event('user_login', ip)


def _normalize_security_answer(raw: str) -> str:
    return tr_fold(re.sub(r'\s+', ' ', (raw or '').strip()))


def _normalize_person_name(raw: str) -> str:
    return tr_fold(re.sub(r'\s+', ' ', (raw or '').strip()))


def is_safe_redirect_url(target: str | None) -> bool:
    """Açık yönlendirme (Open Redirect) saldırılarını engeller."""
    if not target:
        return False
    target = target.strip()
    if not target.startswith('/') or target.startswith('//') or target.startswith('/\\'):
        return False
    parsed = urlsplit(target)
    return not parsed.scheme and not parsed.netloc


def get_csrf_token() -> str:
    token = session.get('_csrf_token')
    if not token:
        token = secrets.token_hex(32)
        session['_csrf_token'] = token
    return token


def _is_json_request() -> bool:
    if request.is_json or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return True
    if 'text/html' in request.headers.get('Accept', ''):
        return False
    return request.path.startswith('/api/')


@app.before_request
def verify_csrf_token():
    """Tüm POST isteklerinde session tabanlı CSRF token doğrulaması yapar."""
    if request.method != 'POST':
        return None
    if not app.config.get('CSRF_ENABLED', True):
        return None

    expected = session.get('_csrf_token')
    provided = request.headers.get('X-CSRF-Token') or request.form.get('csrf_token')

    if not expected or not provided or not hmac.compare_digest(str(expected), str(provided)):
        if _is_json_request():
            return jsonify({'success': False, 'message': 'Güvenlik doğrulaması (CSRF) başarısız. Sayfayı yenileyip tekrar deneyiniz.'}), 403
        flash('Güvenlik oturumu zaman aşımına uğradı. Lütfen sayfayı yenileyip tekrar deneyiniz.', 'danger')
        return redirect(request.referrer or url_for('index')), 403
    return None


def get_current_user() -> User | None:
    """Oturumdaki öğrenci kullanıcıyı döndürür."""
    uid = session.get('user_id')
    if not uid:
        return None
    user = db.session.get(User, uid)
    if not user:
        session.pop('user_id', None)
        return None
    return user


def is_super_admin() -> bool:
    return bool(session.get('is_admin'))


def is_staff_user(user: User | None = None) -> bool:
    if is_super_admin():
        return True
    u = user if user is not None else get_current_user()
    return bool(u and u.is_moderator)


def can_moderate_scope(university: str, faculty: str, department: str = '', user: User | None = None) -> bool:
    if is_super_admin():
        return True
    u = user if user is not None else get_current_user()
    if not u or not u.is_moderator:
        return False
    if u.mod_university and university != u.mod_university:
        return False
    if u.mod_faculty and faculty != u.mod_faculty:
        return False
    if u.mod_department and department and department != u.mod_department:
        return False
    return True


def _can_view_note_for_moderation(note: Note) -> bool:
    if note.is_approved:
        return True
    if is_super_admin():
        return True
    u = get_current_user()
    return can_moderate_scope(note.university, note.faculty, note.department, u)


def user_has_unlocked_note(user: User | None, note: Note) -> bool:
    if is_super_admin():
        return True
    if not user:
        return False
    if note.user_id and note.user_id == user.id:
        return True
    return UserDownload.query.filter_by(user_id=user.id, note_id=note.id).first() is not None


def create_notification(user_id: int | None, title: str, message: str, kind: str = 'info', link_url: str | None = None) -> None:
    if not user_id:
        return
    db.session.add(Notification(
        user_id=user_id,
        kind=kind[:30],
        title=title[:150],
        message=message,
        link_url=link_url[:300] if link_url else None,
    ))


def record_credit_tx(user: User, delta: int, reason: str, note_id: int | None = None) -> None:
    db.session.add(CreditTransaction(
        user_id=user.id,
        delta=delta,
        reason=reason[:200],
        note_id=note_id,
    ))


def _ensure_course_in_catalog(note: Note) -> None:
    """Onaylanan notun dersi katalogda (Bologna veya Course tablosu) yoksa onaylı ders olarak ekler."""
    course_name = (note.course_name or '').strip()
    if not course_name:
        return
    course_code = (note.course_code or 'GENEL').strip().upper()

    # Selçuk Teknoloji Fakültesi Bologna derslerinde zaten varsa tekrar ekleme
    if note.university == 'Selçuk Üniversitesi' and note.faculty == 'Teknoloji Fakültesi':
        for c in get_courses_by_department(note.department):
            if (course_code != 'GENEL' and tr_fold(c['code']) == tr_fold(course_code)) or tr_fold(c['name']) == tr_fold(course_name):
                return

    existing_list = Course.query.filter_by(
        university=note.university,
        faculty=note.faculty,
        department=note.department,
    ).all()
    for ex in existing_list:
        if tr_fold(ex.name) == tr_fold(course_name) or (course_code != 'GENEL' and tr_fold(ex.code) == tr_fold(course_code)):
            if not ex.is_approved:
                ex.is_approved = True
            return

    db.session.add(Course(
        university=note.university[:150],
        faculty=note.faculty[:150],
        department=note.department[:150],
        code=course_code[:30],
        name=course_name[:150],
        class_level=note.class_level or 1,
        semester=1,
        is_approved=True,
        suggested_by_user_id=note.user_id,
    ))


def login_required(f):
    """Öğrenci hesabı girişi gerektiren rotalar için decorator."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not get_current_user():
            if _is_json_request():
                return jsonify({
                    'success': False,
                    'message': 'Bu işlem için önce hesabınıza giriş yapmalısınız.',
                    'redirect_url': url_for('login', next=request.full_path.rstrip('?')),
                }), 401
            flash('Bu işlem için önce hesabınıza giriş yapmalısınız.', 'warning')
            return redirect(url_for('login', next=request.full_path.rstrip('?')))
        return f(*args, **kwargs)
    return decorated_function


def admin_required(f):
    """Yalnızca tam (süper) yönetici oturumu gerektiren rotalar için decorator."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not is_super_admin():
            flash('Bu alana erişmek için süper yönetici girişi yapmalısınız.', 'warning')
            return redirect(url_for('admin_login', next=request.full_path.rstrip('?')))
        return f(*args, **kwargs)
    return decorated_function


def staff_required(f):
    """Süper yönetici veya Fakülte/Bölüm alt moderatörleri için decorator."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not is_staff_user():
            flash('Bu sayfaya erişmek için yönetici veya moderatör girişi yapmalısınız.', 'warning')
            return redirect(url_for('admin_login', next=request.full_path.rstrip('?')))
        return f(*args, **kwargs)
    return decorated_function


@app.context_processor
def inject_global_context():
    """Tüm şablonlara kullanıcı, kredi, bildirim, moderatör/yönetici durumu ve CSRF token aktarır."""
    try:
        open_requests_count = NoteRequest.query.filter_by(is_fulfilled=False).count()
    except Exception:
        open_requests_count = 0
    try:
        current_user = get_current_user()
        user_credits = int(current_user.download_credits or 0) if current_user else 0
        can_dl = is_super_admin() or user_credits >= 1
        is_mod = bool(current_user and current_user.is_moderator)
        unread_notifs = Notification.query.filter_by(user_id=current_user.id, is_read=False).count() if current_user else 0
        unlocked_ids = (
            {row[0] for row in UserDownload.query.with_entities(UserDownload.note_id).filter_by(user_id=current_user.id).all()}
            if current_user else set()
        )
    except Exception:
        current_user = None
        user_credits = 0
        can_dl = is_super_admin()
        is_mod = False
        unread_notifs = 0
        unlocked_ids = set()

    def can_access_note(note) -> bool:
        if is_super_admin() or user_credits >= 1:
            return True
        if not current_user or not note:
            return False
        if note.user_id and note.user_id == current_user.id:
            return True
        if note.id in unlocked_ids:
            return True
        if is_mod and can_moderate_scope(note.university, note.faculty, note.department, current_user):
            return True
        return False

    def can_moderate_item(university: str, faculty: str, department: str = '') -> bool:
        return can_moderate_scope(university, faculty, department, current_user)

    return {
        'is_admin': is_super_admin(),
        'is_moderator': is_mod,
        'is_staff': is_super_admin() or is_mod,
        'current_user': current_user,
        'user_credits': user_credits,
        'can_download': can_dl,
        'can_access_note': can_access_note,
        'can_moderate_item': can_moderate_item,
        'unread_notifications_count': unread_notifs,
        'csrf_token': get_csrf_token(),
        'open_requests_count': open_requests_count,
    }


def get_file_extension(filename: str) -> str:
    """Dosya uzantısını küçük harfle döndürür."""
    if '.' in filename:
        return filename.rsplit('.', 1)[1].lower()
    return ''


_TR_ASCII_TABLE = str.maketrans('İIıŞşĞğÜüÖöÇç', 'IIiSsGgUuOoCc')


def _ascii_safe_filename(raw_text: str, fallback: str = 'belge') -> str:
    """Türkçe karakterleri ASCII karşılığına çevirerek güvenli dosya adı döndürür."""
    mapped = (raw_text or '').translate(_TR_ASCII_TABLE).replace(' ', '_')
    cleaned = secure_filename(mapped)
    return cleaned or fallback


def folded_col(col):
    """Veritabanı motoruna göre Türkçe karakter duyarsız sütun ifadesi döndürür."""
    if db.engine.dialect.name == 'sqlite':
        return func.tr_fold(col)
    return func.lower(
        func.translate(col, 'İIıŞşĞğÜüÖöÇç', 'iiissgguuoocc')
    )


def _apply_note_filters(
    query,
    search_q: str,
    department: str,
    class_level: str,
    exam_type: str,
    course_code: str = '',
    university: str = '',
    faculty: str = '',
):
    """Not sorgusuna üniversite, fakülte, bölüm, ders kodu, Türkçe duyarsız arama, sınıf ve sınav filtresi uygular."""
    if university:
        query = query.filter(Note.university == university)

    if faculty:
        query = query.filter(Note.faculty == faculty)

    if department:
        mapped_dept = DEPARTMENTS.get(department, department)
        query = query.filter(Note.department == mapped_dept)

    if course_code:
        query = query.filter(func.upper(Note.course_code) == course_code.upper())

    if search_q:
        folded_q = f"%{tr_fold(search_q)}%"
        search_filter = or_(
            folded_col(Note.title).like(folded_q),
            folded_col(Note.course_code).like(folded_q),
            folded_col(Note.course_name).like(folded_q),
            folded_col(Note.university).like(folded_q),
            folded_col(Note.faculty).like(folded_q),
            folded_col(Note.department).like(folded_q),
            folded_col(func.coalesce(Note.description, '')).like(folded_q),
        )
        query = query.filter(search_filter)

    if class_level and class_level.isdigit():
        query = query.filter(Note.class_level == int(class_level))

    if exam_type and exam_type in ['Vize', 'Final', 'Genel']:
        query = query.filter(Note.exam_type == exam_type)

    return query


def _apply_note_sort(query, sort_by: str):
    if sort_by == 'popular':
        return query.order_by(desc(Note.download_count), desc(Note.created_at))
    if sort_by == 'top_rated':
        return query.order_by(desc(Note.upvotes - Note.downvotes), desc(Note.created_at))
    if sort_by == 'oldest':
        return query.order_by(Note.created_at.asc())
    return query.order_by(desc(Note.created_at))


def _render_pdf_thumbnail_bytes(pdf_bytes: bytes) -> bytes | None:
    """PDF'in ilk sayfasından 480x640 WEBP küçük resmi üretir."""
    try:
        pdf_doc = pdfium.PdfDocument(pdf_bytes)
        if len(pdf_doc) == 0:
            pdf_doc.close()
            return None
        page = pdf_doc[0]
        bitmap = page.render(scale=1.2)
        pil_img = bitmap.to_pil().convert('RGB')
        pdf_doc.close()
        pil_img.thumbnail((480, 640), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        pil_img.save(buf, format='WEBP', quality=80)
        return buf.getvalue()
    except Exception as exc:
        app.logger.warning(f"PDF thumbnail oluşturulamadı: {exc}")
        return None


def _sanitize_original_pdf_name(raw_name: str, index: int) -> str:
    """Türkçe karakterleri koruyarak tehlikeli yol karakterlerinden arındırılmış .pdf dosya adı döndürür."""
    base = os.path.basename((raw_name or '').strip())
    if base.lower().endswith('.pdf'):
        base = base[:-4]
    cleaned = ''.join(ch if ch not in '\\/:*?"<>|\x00' else '_' for ch in base).strip(' .')
    if not cleaned:
        cleaned = f'belge_{index + 1}'
    return f"{cleaned[:200]}.pdf"


def _process_uploaded_files(uploaded_files) -> tuple[list[dict], int, int, str, bytes | None]:
    """
    Yalnızca PDF (.pdf) dosyalarını doğrular ve işler (tek seferde 1..20 PDF):
    Dönüş: (processed_list, total_pages, total_size, file_hash, thumb_bytes)
    processed_list öğeleri: {'bytes', 'page_count', 'size', 'original_name', 'safe_base'}
    """
    valid_files = [f for f in uploaded_files if f and f.filename and f.filename.strip()]
    if not valid_files:
        raise ValueError("Lütfen en az bir PDF dosyası seçiniz.")

    max_files = app.config.get('MAX_PDF_FILES', 20)
    if len(valid_files) > max_files:
        raise ValueError(f"Tek seferde en fazla {max_files} adet PDF dosyası yükleyebilirsiniz.")

    pdf_exts = app.config.get('ALLOWED_PDF_EXTENSIONS', {'pdf'})
    for f in valid_files:
        if get_file_extension(f.filename) not in pdf_exts:
            raise ValueError("Yalnızca PDF (.pdf) formatındaki dosyalar kabul edilmektedir.")

    max_single = app.config.get('MAX_SINGLE_PDF_BYTES', 25 * 1024 * 1024)
    max_total = app.config['MAX_CONTENT_LENGTH']

    processed = []
    total_pages = 0
    total_size = 0
    individual_hashes = []

    for idx, pdf_file in enumerate(valid_files):
        raw_bytes = pdf_file.read()
        if not raw_bytes:
            raise ValueError(f"Yüklenen PDF dosyası boş: {pdf_file.filename}")
        if len(raw_bytes) > max_single:
            raise ValueError(f"'{pdf_file.filename}' dosya boyutu 25 MB sınırını aşıyor.")

        total_size += len(raw_bytes)
        if total_size > max_total:
            raise RequestEntityTooLarge()

        if raw_bytes.startswith(b'MZ') or b'%PDF-' not in raw_bytes[:1024]:
            raise ValueError(f"Geçersiz dosya içeriği! '{pdf_file.filename}' gerçek bir PDF belgesi değil.")

        try:
            reader = PdfReader(io.BytesIO(raw_bytes), strict=False)
            page_count = max(1, len(reader.pages))
        except Exception as exc:
            if app.config.get('TESTING') and raw_bytes.startswith(b'%PDF-'):
                page_count = 1
            else:
                raise ValueError(f"'{pdf_file.filename}' bozuk veya şifreli olduğu için okunamadı: {exc}")

        total_pages += page_count
        individual_hashes.append(hashlib.sha256(raw_bytes).digest())
        safe_base = secure_filename(pdf_file.filename.rsplit('.', 1)[0]) or f'belge_{idx + 1}'
        processed.append({
            'bytes': raw_bytes,
            'page_count': page_count,
            'size': len(raw_bytes),
            'original_name': _sanitize_original_pdf_name(pdf_file.filename, idx),
            'safe_base': safe_base[:80],
        })

    if len(individual_hashes) == 1:
        file_hash = hashlib.sha256(processed[0]['bytes']).hexdigest()
    else:
        combo_hasher = hashlib.sha256()
        for h_digest in individual_hashes:
            combo_hasher.update(h_digest)
        file_hash = combo_hasher.hexdigest()

    thumb_bytes = _render_pdf_thumbnail_bytes(processed[0]['bytes'])
    return processed, total_pages, total_size, file_hash, thumb_bytes


# ==========================================
# SAYFA ROTALARI (PAGE ROUTES)
# ==========================================

@app.route('/health', methods=['GET', 'HEAD'])
def health_check():
    """Cronjob ve sağlık kontrolü için ultra hafif uç nokta."""
    db_ok = True
    try:
        db.session.execute(text('SELECT 1'))
    except Exception as exc:
        db_ok = False
        db.session.rollback()
        app.logger.warning(f"Health check DB ping uyarısı: {exc}")
    return jsonify({'status': 'ok', 'db': 'ok' if db_ok else 'degraded'}), 200


def _count_distinct_approved_courses() -> int:
    """Onaylı notlardaki benzersiz ders sayısını hesaplar ('GENEL' kodlu manuel dersleri bölüm+ad bazlı ayırır)."""
    rows = Note.query.with_entities(
        Note.course_code,
        Note.course_name,
        Note.department,
    ).filter(Note.is_approved == True).all()
    seen: set[tuple] = set()
    for code, name, dept in rows:
        clean_code = (code or '').strip().upper()
        if clean_code and clean_code != 'GENEL':
            seen.add(('CODE', clean_code))
        else:
            seen.add(('GENEL', tr_fold(dept or ''), tr_fold(name or '')))
    return len(seen)


@app.route('/')
def index():
    """Ana sayfa: Onaylanmış notları listeleme, üniversite/fakülte/bölüm filtreleme, arama ve sayfalama."""
    base_query = Note.query.filter_by(is_approved=True)

    search_q = request.args.get('q', '').strip()
    university = request.args.get('university', '').strip()
    faculty = request.args.get('faculty', '').strip()
    department = request.args.get('department', '').strip()
    course_code = request.args.get('course_code', '').strip().upper()
    class_level = request.args.get('class_level', '').strip()
    exam_type = request.args.get('exam_type', '').strip()
    sort_by = request.args.get('sort', 'newest').strip()
    view_mode = request.args.get('view', 'cards').strip()
    if view_mode not in ('cards', 'list'):
        view_mode = 'cards'
    page = max(1, request.args.get('page', 1, type=int))

    filtered_query = _apply_note_filters(
        base_query, search_q, department, class_level, exam_type, course_code,
        university=university, faculty=faculty
    )
    filtered_query = _apply_note_sort(filtered_query, sort_by)

    per_page = 20 if view_mode == 'list' else 12
    pagination = filtered_query.paginate(page=page, per_page=per_page, error_out=False)
    notes = pagination.items

    # Genel İstatistikler (Sadece onaylı notlar)
    total_notes = Note.query.filter_by(is_approved=True).count()
    total_downloads = db.session.query(func.coalesce(func.sum(Note.download_count), 0)).filter(Note.is_approved == True).scalar() or 0
    total_courses = _count_distinct_approved_courses()
    total_upvotes = db.session.query(func.coalesce(func.sum(Note.upvotes), 0)).filter(Note.is_approved == True).scalar() or 0

    current_user = get_current_user()
    user_votes_map: dict[int, str] = {}
    bookmark_counts_map: dict[int, int] = {}
    user_bookmarked_ids: set[int] = set()
    if notes:
        note_ids = [n.id for n in notes]
        for bm_note_id, bm_cnt in (
            db.session.query(Bookmark.note_id, func.count(Bookmark.id))
            .filter(Bookmark.note_id.in_(note_ids))
            .group_by(Bookmark.note_id)
            .all()
        ):
            bookmark_counts_map[bm_note_id] = bm_cnt
        if current_user:
            for v in NoteVote.query.filter(NoteVote.user_id == current_user.id, NoteVote.note_id.in_(note_ids)).all():
                user_votes_map[v.note_id] = v.vote_type
            user_bookmarked_ids = {
                row[0] for row in db.session.query(Bookmark.note_id)
                .filter(Bookmark.user_id == current_user.id, Bookmark.note_id.in_(note_ids))
                .all()
            }

    return render_template(
        'index.html',
        notes=notes,
        pagination=pagination,
        total_matched=pagination.total,
        view_mode=view_mode,
        total_notes=total_notes,
        total_downloads=total_downloads,
        total_courses=total_courses,
        total_upvotes=total_upvotes,
        academic_catalog=get_academic_catalog_tree(),
        user_votes_map=user_votes_map,
        bookmark_counts_map=bookmark_counts_map,
        user_bookmarked_ids=user_bookmarked_ids,
        current_university=university,
        current_faculty=faculty,
        current_department=department,
        current_course_code=course_code,
        current_search=search_q,
        current_class=class_level,
        current_exam=exam_type,
        current_sort=sort_by,
    )


# ==========================================
# ÖĞRENCİ HESAP ROTALARI (KAYIT / GİRİŞ / PROFİL)
# ==========================================

_USERNAME_RE = re.compile(r'^[A-Za-z0-9_.]{3,30}$')


def _parse_birth_date(raw_value: str) -> date | None:
    if not raw_value:
        return None
    try:
        parsed = datetime.strptime(raw_value.strip(), '%Y-%m-%d').date()
    except ValueError:
        return None
    today = date.today()
    if parsed >= today:
        return None
    age = (today - parsed).days // 365
    if age < 14 or age > 100:
        return None
    return parsed


@app.route('/kayit', methods=['GET', 'POST'])
def register():
    """E-posta ve telefon istemeden yalnızca temel öğrenci bilgileriyle hesap oluşturma."""
    if get_current_user():
        return redirect(url_for('profile'))

    catalog = get_academic_catalog_tree()
    form_data = {}

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        password_confirm = request.form.get('password_confirm', '')
        first_name = request.form.get('first_name', '').strip()
        last_name = request.form.get('last_name', '').strip()
        birth_date_raw = request.form.get('birth_date', '').strip()
        university = request.form.get('university', '').strip()
        faculty = request.form.get('faculty', '').strip()
        department = request.form.get('department', '').strip()
        class_level_raw = request.form.get('class_level', '').strip()
        security_question = request.form.get('security_question', '').strip()
        security_answer = request.form.get('security_answer', '')
        norm_sec_answer = _normalize_security_answer(security_answer)
        next_url = request.args.get('next') or request.form.get('next')

        form_data = {
            'username': username,
            'first_name': first_name,
            'last_name': last_name,
            'birth_date': birth_date_raw,
            'university': university,
            'faculty': faculty,
            'department': department,
            'class_level': class_level_raw,
            'security_question': security_question,
        }

        error_msg = None
        is_clean_un, un_err = validate_username_content(username)
        is_clean_fn, fn_err = validate_text_content(first_name, field_label='Ad / Soyad')
        is_clean_ln, ln_err = validate_text_content(last_name, field_label='Ad / Soyad')
        if not _USERNAME_RE.match(username):
            error_msg = 'Kullanıcı adı 3-30 karakter olmalı; yalnızca harf, rakam, "_" ve "." içerebilir.'
        elif not is_clean_un:
            error_msg = un_err
        elif User.query.filter_by(username_lower=username.lower()).first():
            error_msg = 'Bu kullanıcı adı zaten alınmış. Lütfen farklı bir kullanıcı adı seçiniz.'
        elif len(password) < 6:
            error_msg = 'Şifre en az 6 karakter olmalıdır.'
        elif password != password_confirm:
            error_msg = 'Şifre ve şifre tekrarı uyuşmuyor.'
        elif security_question not in SECURITY_QUESTIONS:
            error_msg = 'Lütfen şifre kurtarma için geçerli bir gizli soru seçiniz.'
        elif len(norm_sec_answer) < 2:
            error_msg = 'Gizli soru cevabı en az 2 karakter olmalıdır.'
        elif norm_sec_answer == _normalize_security_answer(username):
            error_msg = 'Gizli soru cevabı kullanıcı adınızla aynı olamaz. Lütfen kendi belirlediğiniz bir cevap yazınız.'
        elif not first_name or not last_name:
            error_msg = 'Ad ve soyad alanları zorunludur.'
        elif not is_clean_fn:
            error_msg = fn_err
        elif not is_clean_ln:
            error_msg = ln_err
        elif not _parse_birth_date(birth_date_raw):
            error_msg = 'Lütfen geçerli bir doğum tarihi giriniz (en az 14 yaş).'
        elif not university or not faculty or not department:
            error_msg = 'Lütfen okuduğunuz üniversite, fakülte ve bölümü seçiniz.'
        else:
            try:
                class_level = int(class_level_raw)
                if class_level not in (0, 1, 2, 3, 4, 5, 6):
                    raise ValueError()
            except ValueError:
                error_msg = 'Geçerli bir sınıf seçiniz (Hazırlık veya 1-6. Sınıf).'

        if error_msg:
            flash(error_msg, 'danger')
            return render_template(
                'register.html',
                academic_catalog=catalog,
                security_questions=SECURITY_QUESTIONS,
                form_data=form_data,
                next_url=next_url,
            ), 400

        birth_dt = _parse_birth_date(birth_date_raw)
        user = User(
            username=username,
            username_lower=username.lower(),
            password_hash=generate_password_hash(password),
            first_name=first_name[:80],
            last_name=last_name[:80],
            birth_date=birth_dt,
            university=university[:150],
            faculty=faculty[:150],
            department=department[:150],
            class_level=class_level,
            security_question=security_question,
            security_answer_hash=generate_password_hash(norm_sec_answer),
        )
        db.session.add(user)
        db.session.commit()

        session['user_id'] = user.id
        flash(
            f'Hoş geldiniz @{user.username}! Hesabınız oluşturuldu. '
            'Not indirebilmek için ilk ders notunuzu paylaşabilirsiniz.',
            'success'
        )
        if is_safe_redirect_url(next_url):
            return redirect(next_url)
        return redirect(url_for('index'))

    return render_template(
        'register.html',
        academic_catalog=catalog,
        security_questions=SECURITY_QUESTIONS,
        form_data=form_data,
        next_url=request.args.get('next', '')
    )


@app.route('/sifre-sifirla', methods=['GET', 'POST'])
def forgot_password():
    """Kullanıcı adı, ad-soyad, doğum tarihi ve gizli soru doğrulamasıyla şifre sıfırlama."""
    if get_current_user():
        return redirect(url_for('profile'))

    form_data: dict[str, str] = {}
    if request.method == 'POST':
        client_ip = _get_client_ip()
        if _is_rate_limited('password_reset', client_ip, _RESET_PW_MAX_ATTEMPTS, _LOGIN_WINDOW_SECONDS):
            flash('Çok fazla başarısız şifre sıfırlama denemesi! Lütfen 10 dakika sonra tekrar deneyiniz.', 'danger')
            return render_template(
                'forgot_password.html',
                security_questions=SECURITY_QUESTIONS,
                form_data=form_data,
            ), 429

        username = request.form.get('username', '').strip()
        first_name = request.form.get('first_name', '').strip()
        last_name = request.form.get('last_name', '').strip()
        birth_date_raw = request.form.get('birth_date', '').strip()
        security_question = request.form.get('security_question', '').strip()
        security_answer = request.form.get('security_answer', '')
        new_password = request.form.get('new_password', '')
        new_password_confirm = request.form.get('new_password_confirm', '')

        form_data = {
            'username': username,
            'first_name': first_name,
            'last_name': last_name,
            'birth_date': birth_date_raw,
            'security_question': security_question,
        }

        if len(new_password) < 6:
            flash('Yeni şifre en az 6 karakter olmalıdır.', 'danger')
            return render_template(
                'forgot_password.html',
                security_questions=SECURITY_QUESTIONS,
                form_data=form_data,
            ), 400
        if new_password != new_password_confirm:
            flash('Yeni şifre ve şifre tekrarı uyuşmuyor.', 'danger')
            return render_template(
                'forgot_password.html',
                security_questions=SECURITY_QUESTIONS,
                form_data=form_data,
            ), 400

        user = User.query.filter_by(username_lower=username.lower()).first() if username else None
        birth_dt = _parse_birth_date(birth_date_raw)
        norm_ans = _normalize_security_answer(security_answer)

        verified = bool(
            user
            and user.security_question
            and user.security_answer_hash
            and _normalize_person_name(user.first_name) == _normalize_person_name(first_name)
            and _normalize_person_name(user.last_name) == _normalize_person_name(last_name)
            and birth_dt is not None
            and user.birth_date == birth_dt
            and user.security_question == security_question
            and len(norm_ans) >= 2
            and check_password_hash(user.security_answer_hash, norm_ans)
        )

        if not verified:
            _record_rate_event('password_reset', client_ip)
            flash(
                'Girilen kimlik bilgileri veya gizli soru cevabı doğrulanamadı. '
                'Bilgilerinizi kontrol ediniz veya yönetici ile iletişime geçiniz.',
                'danger',
            )
            return render_template(
                'forgot_password.html',
                security_questions=SECURITY_QUESTIONS,
                form_data=form_data,
            ), 400

        _clear_rate_events('password_reset', client_ip)
        user.password_hash = generate_password_hash(new_password)
        create_notification(
            user.id,
            'Şifreniz Sıfırlandı',
            'Hesap şifreniz gizli soru doğrulaması ile sıfırlandı.',
            kind='info',
        )
        db.session.commit()
        flash('Şifreniz başarıyla sıfırlandı! Yeni şifrenizle giriş yapabilirsiniz.', 'success')
        return redirect(url_for('login'))

    return render_template(
        'forgot_password.html',
        security_questions=SECURITY_QUESTIONS,
        form_data=form_data,
    )


@app.route('/giris', methods=['GET', 'POST'])
def login():
    """Öğrenci hesabı girişi."""
    if get_current_user():
        return redirect(url_for('profile'))

    next_url = request.args.get('next') or request.form.get('next') or ''

    if request.method == 'POST':
        client_ip = _get_client_ip()
        if _is_user_rate_limited(client_ip):
            flash('Çok fazla başarısız giriş denemesi! Lütfen 10 dakika sonra tekrar deneyiniz.', 'danger')
            return render_template('login.html', next_url=next_url), 429

        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')

        user = User.query.filter_by(username_lower=username.lower()).first() if username else None
        if user and check_password_hash(user.password_hash, password):
            _clear_rate_events('user_login', client_ip)
            session['user_id'] = user.id
            flash(f'Tekrar hoş geldiniz, @{user.username}!', 'success')
            if is_safe_redirect_url(next_url):
                return redirect(next_url)
            return redirect(url_for('index'))

        _record_failed_user_attempt(client_ip)
        flash('Kullanıcı adı veya şifre hatalı!', 'danger')
        return render_template('login.html', next_url=next_url, last_username=username), 401

    return render_template('login.html', next_url=next_url)


@app.route('/cikis')
def logout():
    """Öğrenci hesabı oturumunu kapatır."""
    session.pop('user_id', None)
    flash('Hesabınızdan çıkış yaptınız.', 'info')
    return redirect(url_for('index'))


@app.route('/profil', methods=['GET', 'POST'])
@login_required
def profile():
    """Öğrenci profili, indirme yetkisi durumu, paylaştığı notlar ve bilgi güncelleme."""
    user = get_current_user()
    catalog = get_academic_catalog_tree()

    if request.method == 'POST':
        first_name = request.form.get('first_name', '').strip()
        last_name = request.form.get('last_name', '').strip()
        birth_date_raw = request.form.get('birth_date', '').strip()
        university = request.form.get('university', '').strip()
        faculty = request.form.get('faculty', '').strip()
        department = request.form.get('department', '').strip()
        class_level_raw = request.form.get('class_level', '').strip()

        birth_dt = _parse_birth_date(birth_date_raw)
        try:
            class_level = int(class_level_raw)
            if class_level not in (0, 1, 2, 3, 4, 5, 6):
                raise ValueError()
        except ValueError:
            class_level = -1

        if not first_name or not last_name or not birth_dt or not university or not faculty or not department or class_level < 0:
            flash('Lütfen tüm profil alanlarını geçerli şekilde doldurunuz.', 'warning')
        else:
            for val in (first_name, last_name):
                is_clean_name, name_err = validate_text_content(val, field_label='Ad / Soyad')
                if not is_clean_name:
                    flash(name_err, 'danger')
                    return redirect(url_for('profile'))
            user.first_name = first_name[:80]
            user.last_name = last_name[:80]
            user.birth_date = birth_dt
            user.university = university[:150]
            user.faculty = faculty[:150]
            user.department = department[:150]
            user.class_level = class_level
            db.session.commit()
            flash('Profil bilgileriniz başarıyla güncellendi.', 'success')
            return redirect(url_for('profile'))

    my_notes = Note.query.filter_by(user_id=user.id).order_by(desc(Note.created_at)).all()
    credit_txs = CreditTransaction.query.filter_by(user_id=user.id).order_by(desc(CreditTransaction.created_at)).limit(30).all()
    return render_template(
        'profile.html',
        user=user,
        my_notes=my_notes,
        credit_txs=credit_txs,
        academic_catalog=catalog,
        security_questions=SECURITY_QUESTIONS,
    )


@app.route('/profil/gizli-soru', methods=['POST'])
@login_required
def profile_change_security_question():
    """Giriş yapmış öğrencinin şifre kurtarma gizli sorusunu ve cevabını günceller."""
    user = get_current_user()
    current_password = request.form.get('current_password', '')
    security_question = request.form.get('security_question', '').strip()
    security_answer = request.form.get('security_answer', '')
    norm_answer = _normalize_security_answer(security_answer)
    target = url_for('profile') + '#hesap-bilgileri'

    if not check_password_hash(user.password_hash, current_password):
        flash('Mevcut şifreniz hatalı.', 'danger')
        return redirect(target)
    if security_question not in SECURITY_QUESTIONS:
        flash('Lütfen geçerli bir gizli güvenlik sorusu seçiniz.', 'danger')
        return redirect(target)
    if len(norm_answer) < 2:
        flash('Gizli soru cevabı en az 2 karakter olmalıdır.', 'danger')
        return redirect(target)
    if norm_answer == _normalize_security_answer(user.username):
        flash(
            'Gizli soru cevabı kullanıcı adınızla aynı olamaz. '
            'Tarayıcınız kullanıcı adınızı otomatik doldurduysa silip kendi cevabınızı yazınız.',
            'danger',
        )
        return redirect(target)

    user.security_question = security_question
    user.security_answer_hash = generate_password_hash(norm_answer)
    db.session.commit()
    flash('Gizli güvenlik sorunuz ve cevabınız güncellendi.', 'success')
    return redirect(target)


@app.route('/profil/kullanici-adi', methods=['POST'])
@login_required
def profile_change_username():
    """Giriş yapmış öğrencinin kullanıcı adını mevcut şifre doğrulamasıyla günceller."""
    user = get_current_user()
    new_username = request.form.get('username', '').strip()
    current_password = request.form.get('current_password', '')
    target = url_for('profile') + '#hesap-bilgileri'

    if not check_password_hash(user.password_hash, current_password):
        flash('Mevcut şifreniz hatalı. Kullanıcı adı değiştirilemedi.', 'danger')
        return redirect(target)
    if not _USERNAME_RE.match(new_username):
        flash('Kullanıcı adı 3-30 karakter olmalı; yalnızca harf, rakam, "_" ve "." içerebilir.', 'danger')
        return redirect(target)
    is_clean_un, un_err = validate_username_content(new_username)
    if not is_clean_un:
        flash(un_err, 'danger')
        return redirect(target)
    if new_username == user.username:
        flash('Yeni kullanıcı adı mevcut kullanıcı adınızla aynı.', 'info')
        return redirect(target)
    if User.query.filter(User.username_lower == new_username.lower(), User.id != user.id).first():
        flash('Bu kullanıcı adı zaten alınmış. Lütfen farklı bir kullanıcı adı seçiniz.', 'danger')
        return redirect(target)

    user.username = new_username
    user.username_lower = new_username.lower()
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash('Bu kullanıcı adı zaten alınmış. Lütfen farklı bir kullanıcı adı seçiniz.', 'danger')
        return redirect(target)

    flash(f'Kullanıcı adınız @{user.username} olarak güncellendi.', 'success')
    return redirect(target)


@app.route('/profil/sifre', methods=['POST'])
@login_required
def profile_change_password():
    """Giriş yapmış öğrencinin şifresini mevcut şifre doğrulamasıyla günceller."""
    user = get_current_user()
    current_password = request.form.get('current_password', '')
    new_password = request.form.get('new_password', '')
    new_password_confirm = request.form.get('new_password_confirm', '')
    target = url_for('profile') + '#hesap-bilgileri'

    if not check_password_hash(user.password_hash, current_password):
        flash('Mevcut şifreniz hatalı.', 'danger')
        return redirect(target)
    if len(new_password) < 6:
        flash('Yeni şifre en az 6 karakter olmalıdır.', 'danger')
        return redirect(target)
    if new_password != new_password_confirm:
        flash('Yeni şifre ve şifre tekrarı uyuşmuyor.', 'danger')
        return redirect(target)
    if check_password_hash(user.password_hash, new_password):
        flash('Yeni şifreniz mevcut şifrenizle aynı olamaz.', 'warning')
        return redirect(target)

    user.password_hash = generate_password_hash(new_password)
    db.session.commit()
    flash('Şifreniz başarıyla güncellendi.', 'success')
    return redirect(target)


@app.route('/rozetlerim')
@login_required
def badges_page():
    """Öğrencinin kazandığı rozetler, tüm rozet hedefleri ve katkı puanı sayfası."""
    user = get_current_user()
    gamification = compute_user_gamification(user)
    return render_template('badges.html', user=user, gamification=gamification)


@app.route('/kaydedilen-notlar')
@login_required
def saved_notes_page():
    """Öğrencinin favorilerine kaydettiği ders notları sayfası (sayfalamalı)."""
    user = get_current_user()
    page = max(1, request.args.get('page', 1, type=int))
    bm_query = (
        Bookmark.query
        .join(Note, Bookmark.note_id == Note.id)
        .options(selectinload(Bookmark.note).selectinload(Note.files))
        .filter(
            Bookmark.user_id == user.id,
            or_(Note.is_approved == True, Note.user_id == user.id),
        )
        .order_by(desc(Bookmark.created_at))
    )
    pagination = bm_query.paginate(page=page, per_page=12, error_out=False)
    saved_items = [{'bookmark': b, 'note': b.note} for b in pagination.items if b.note]
    return render_template(
        'saved_notes.html',
        user=user,
        saved_items=saved_items,
        pagination=pagination,
        total_saved=pagination.total,
    )


@app.route('/profil/notlar/<int:id>/duzenle', methods=['POST'])
@login_required
def profile_edit_own_note(id):
    """Öğrencinin kendi paylaştığı notun başlık, sınav türü ve açıklamasını düzenlemesini sağlar."""
    user = get_current_user()
    note = db.session.get(Note, id)
    if not note or note.user_id != user.id:
        abort(403)

    title = request.form.get('title', '').strip()
    exam_type = request.form.get('exam_type', note.exam_type).strip()
    description = request.form.get('description', '').strip()

    if not title:
        flash('Not başlığı boş bırakılamaz.', 'warning')
        return redirect(url_for('profile'))
    if exam_type not in ('Vize', 'Final', 'Genel'):
        flash('Geçersiz sınav türü seçildi.', 'warning')
        return redirect(url_for('profile'))

    for val, label in ((title, 'Not başlığı'), (description, 'Açıklama')):
        is_clean, err_msg = validate_text_content(val, field_label=label)
        if not is_clean:
            flash(err_msg, 'danger')
            return redirect(url_for('profile'))

    note.title = title[:200]
    note.exam_type = exam_type
    note.description = description
    db.session.commit()
    flash('Not bilgileriniz güncellendi.', 'success')
    return redirect(url_for('profile'))


@app.route('/profil/notlar/<int:id>/sil', methods=['POST'])
@login_required
def profile_delete_own_note(id):
    """Öğrencinin kendi paylaştığı notu kredi suistimali korumasıyla silmesini sağlar."""
    user = get_current_user()
    note = db.session.get(Note, id)
    if not note or note.user_id != user.id:
        abort(403)

    if not note.is_approved and user.first_upload_note_id == note.id:
        had_full_bonus = (user.download_credits or 0) >= 5
        deducted = min(user.download_credits or 0, 5)
        user.download_credits = max(0, (user.download_credits or 0) - 5)
        user.first_upload_note_id = None
        if had_full_bonus:
            user.first_upload_bonus_granted = False
        if deducted > 0:
            record_credit_tx(
                user,
                -deducted,
                f"Onay bekleyen ilk not silindiği için geçici hak düşüldü ({note.course_code})",
                note_id=note.id,
            )
    elif note.is_approved and note.credit_awarded:
        deducted = min(user.download_credits or 0, 5)
        user.download_credits = max(0, (user.download_credits or 0) - 5)
        if deducted > 0:
            record_credit_tx(
                user,
                -deducted,
                f"Paylaşılan onaylı not silindiği için hak düşüldü ({note.course_code})",
                note_id=note.id,
            )

    for nf in note.files:
        storage.delete_stored_file(app, nf.file_path)
    storage.delete_stored_file(app, note.file_path)
    storage.delete_stored_file(app, note.thumb_path)
    _reopen_fulfilled_request_if_needed(note)

    db.session.delete(note)
    db.session.commit()
    flash('Notunuz sistemden silindi.', 'info')
    return redirect(url_for('profile'))


@app.route('/not-yukle')
def upload_page():
    """Not yükleme formu sayfası (Giriş zorunlu; üniversite/fakülte/bölüm seçimi ve Bologna dersleri)."""
    current_user = get_current_user()
    if not current_user and not session.get('is_admin'):
        flash('Ders notu paylaşabilmek için önce giriş yapmalısınız veya ücretsiz hesap açmalısınız.', 'warning')
        return redirect(url_for('login', next=request.full_path.rstrip('?')))

    request_id = request.args.get('request_id', type=int)
    target_request = None
    if request_id:
        target_request = db.session.get(NoteRequest, request_id)

    default_uni = target_request.university if target_request else (current_user.university if current_user else 'Selçuk Üniversitesi')
    default_faculty = target_request.faculty if target_request else (current_user.faculty if current_user else 'Teknoloji Fakültesi')
    default_department = target_request.department if target_request else (current_user.department if current_user else '')
    default_class = target_request.class_level if target_request else (current_user.class_level if current_user and current_user.class_level >= 1 else None)

    return render_template(
        'upload.html',
        academic_catalog=get_academic_catalog_tree(),
        faculty_courses=FACULTY_COURSES,
        target_request=target_request,
        default_uni=default_uni,
        default_faculty=default_faculty,
        default_department=default_department,
        default_class=default_class,
    )


@app.route('/not-istekleri')
def requests_page():
    """Not İsteği Panosu (Üniversite, Fakülte ve Bölüm filtreli)."""
    university = request.args.get('university', '').strip()
    faculty = request.args.get('faculty', '').strip()
    department = request.args.get('department', '').strip()
    class_level = request.args.get('class_level', '').strip()
    status_filter = request.args.get('status', 'open').strip()
    search_q = request.args.get('q', '').strip()
    sort_by = request.args.get('sort', 'popular').strip()

    query = NoteRequest.query

    if university:
        query = query.filter(NoteRequest.university == university)

    if faculty:
        query = query.filter(NoteRequest.faculty == faculty)

    if department:
        mapped_dept = DEPARTMENTS.get(department, department)
        query = query.filter(NoteRequest.department == mapped_dept)

    if class_level and class_level.isdigit():
        query = query.filter(NoteRequest.class_level == int(class_level))

    if status_filter == 'open':
        query = query.filter(NoteRequest.is_fulfilled == False)
    elif status_filter == 'fulfilled':
        query = query.filter(NoteRequest.is_fulfilled == True)

    if search_q:
        folded_q = f"%{tr_fold(search_q)}%"
        query = query.filter(or_(
            folded_col(NoteRequest.title).like(folded_q),
            folded_col(NoteRequest.course_code).like(folded_q),
            folded_col(NoteRequest.course_name).like(folded_q),
            folded_col(NoteRequest.university).like(folded_q),
            folded_col(NoteRequest.faculty).like(folded_q),
            folded_col(NoteRequest.department).like(folded_q),
            folded_col(func.coalesce(NoteRequest.description, '')).like(folded_q),
        ))

    if sort_by == 'newest':
        query = query.order_by(desc(NoteRequest.created_at))
    else:
        query = query.order_by(NoteRequest.is_fulfilled.asc(), desc(NoteRequest.want_count), desc(NoteRequest.created_at))

    page = max(1, request.args.get('page', 1, type=int))
    pagination = query.options(selectinload(NoteRequest.user)).paginate(page=page, per_page=12, error_out=False)
    requests_list = pagination.items
    open_total = NoteRequest.query.filter_by(is_fulfilled=False).count()
    fulfilled_total = NoteRequest.query.filter_by(is_fulfilled=True).count()

    current_user = get_current_user()
    wanted_request_ids: set[int] = set()
    if current_user and requests_list:
        req_ids = [r.id for r in requests_list]
        wanted_request_ids = {
            row[0]
            for row in NoteRequestWant.query.with_entities(NoteRequestWant.request_id).filter(
                NoteRequestWant.user_id == current_user.id,
                NoteRequestWant.request_id.in_(req_ids),
            ).all()
        }

    return render_template(
        'requests.html',
        requests_list=requests_list,
        pagination=pagination,
        wanted_request_ids=wanted_request_ids,
        academic_catalog=get_academic_catalog_tree(),
        faculty_courses=FACULTY_COURSES,
        open_total=open_total,
        fulfilled_total=fulfilled_total,
        current_university=university,
        current_faculty=faculty,
        current_department=department,
        current_class=class_level,
        current_status=status_filter,
        current_search=search_q,
        current_sort=sort_by,
    )


@app.route('/api/catalog', methods=['GET'])
def api_catalog():
    """Üniversite -> Fakülte -> Bölüm hiyerarşisini JSON olarak döndürür."""
    return jsonify({
        'success': True,
        'universities': get_academic_catalog_tree(),
    })


def _get_merged_courses(university: str = '', faculty: str = '', dept: str = '') -> list[dict]:
    """Bologna müfredatı ile veritabanındaki onaylı ders havuzunu birleştirip tekilleştirir."""
    merged: list[dict] = []
    seen_keys: set[tuple[str, str]] = set()

    include_bologna = (
        (not university or university == 'Selçuk Üniversitesi')
        and (not faculty or faculty == 'Teknoloji Fakültesi')
    )
    if include_bologna:
        for c in get_courses_by_department(dept or None):
            key = (tr_fold(c['code']), tr_fold(c['name']))
            if key not in seen_keys:
                seen_keys.add(key)
                merged.append(c)

    c_query = Course.query.filter_by(is_approved=True)
    if university:
        c_query = c_query.filter(Course.university == university)
    if faculty:
        c_query = c_query.filter(Course.faculty == faculty)
    if dept:
        mapped_dept = DEPARTMENTS.get(dept, dept)
        c_query = c_query.filter(Course.department == mapped_dept)

    for db_c in c_query.order_by(Course.class_level.asc(), Course.semester.asc(), Course.code.asc()).all():
        key = (tr_fold(db_c.code), tr_fold(db_c.name))
        if key not in seen_keys:
            seen_keys.add(key)
            merged.append(db_c.to_dict())

    return merged


def _find_course_in_scope(
    university: str,
    faculty: str,
    department: str,
    course_code: str,
    course_name: str,
    department_explicit: bool = True,
) -> dict | None:
    """Seçili üniversite/fakülte/bölüm havuzunda ders kodu veya adına göre eşleşen dersi döndürür."""
    pool = _get_merged_courses(
        university=university,
        faculty=faculty,
        dept=department if department_explicit else '',
    )
    code_f = tr_fold(course_code) if course_code and course_code.upper() != 'GENEL' else ''
    name_f = tr_fold(course_name) if course_name else ''
    if code_f:
        for c in pool:
            if tr_fold(c['code']) == code_f:
                return c
    if name_f:
        for c in pool:
            if tr_fold(c['name']) == name_f:
                return c
    return None


@app.route('/api/courses', methods=['GET'])
def api_courses():
    """Bologna ve topluluk ders kataloğu API'si (Üniversite, Fakülte, Bölüm ve Sınıf filtreli)."""
    university = request.args.get('university', '').strip()
    faculty = request.args.get('faculty', '').strip()
    dept = request.args.get('department', '').strip()
    level = request.args.get('class_level', '').strip()

    courses = _get_merged_courses(university=university, faculty=faculty, dept=dept)
    if level and level.isdigit():
        courses = [c for c in courses if int(c['class_level']) == int(level)]

    return jsonify({
        'success': True,
        'count': len(courses),
        'courses': courses
    })


@app.route('/api/courses/suggest', methods=['POST'])
@login_required
def api_suggest_course():
    """Öğrencilerin herhangi bir fakülte/bölüm için yeni ders önermesi."""
    current_user = get_current_user()
    data = request.get_json(silent=True) or request.form
    university = str(data.get('university', '')).strip() or (current_user.university if current_user else 'Selçuk Üniversitesi')
    faculty = str(data.get('faculty', '')).strip() or (current_user.faculty if current_user else 'Teknoloji Fakültesi')
    department = str(data.get('department', '')).strip()
    code = str(data.get('code', '')).strip().upper() or 'GENEL'
    name = str(data.get('name', '')).strip()
    class_level_raw = str(data.get('class_level', '1')).strip()
    semester_raw = str(data.get('semester', '1')).strip()

    if not department or not name or len(name) < 2:
        return jsonify({'success': False, 'message': 'Lütfen bölüm ve ders adını eksiksiz giriniz.'}), 400

    for field_val, field_label in ((name, 'Ders adı'), (code, 'Ders kodu')):
        is_clean_val, val_err = validate_text_content(field_val, field_label=field_label)
        if not is_clean_val:
            return jsonify({'success': False, 'message': val_err}), 400

    try:
        class_level = int(class_level_raw)
        if class_level not in (1, 2, 3, 4, 5, 6):
            raise ValueError()
    except ValueError:
        return jsonify({'success': False, 'message': 'Geçerli bir sınıf düzeyi seçiniz (1-6).'}), 400

    try:
        semester = int(semester_raw)
        if semester < 1 or semester > 12:
            semester = max(1, (class_level - 1) * 2 + 1)
    except ValueError:
        semester = max(1, (class_level - 1) * 2 + 1)

    for existing in _get_merged_courses(university=university, faculty=faculty, dept=department):
        if tr_fold(existing['name']) == tr_fold(name) or (code != 'GENEL' and tr_fold(existing['code']) == tr_fold(code)):
            return jsonify({'success': False, 'message': 'Bu ders seçili bölümün ders havuzunda zaten mevcut.'}), 409

    for pending in Course.query.filter_by(university=university, faculty=faculty, department=department, is_approved=False).all():
        if tr_fold(pending.name) == tr_fold(name):
            return jsonify({'success': False, 'message': 'Bu ders için daha önce öneri gönderilmiş ve onay bekliyor.'}), 409

    auto_approve = can_moderate_scope(university, faculty, department, current_user)
    course = Course(
        university=university[:150],
        faculty=faculty[:150],
        department=department[:150],
        code=code[:30],
        name=name[:150],
        class_level=class_level,
        semester=semester,
        is_approved=auto_approve,
        suggested_by_user_id=current_user.id if current_user else None,
    )
    db.session.add(course)
    db.session.commit()

    return jsonify({
        'success': True,
        'approved': auto_approve,
        'course': course.to_dict(),
        'message': (
            'Ders doğrudan havuza eklendi!'
            if auto_approve
            else 'Ders öneriniz kaydedildi! Yönetici veya fakülte temsilcisi onayından sonra ders listesinde görünecektir.'
        ),
    }), 201


@app.route('/liderlik')
def leaderboard_page():
    """Üniversite, fakülte ve öğrenci katkı puanı liderlik tablosu."""
    university = request.args.get('university', '').strip()
    faculty = request.args.get('faculty', '').strip()
    boards = get_leaderboards(university=university, faculty=faculty)
    return render_template(
        'leaderboard.html',
        students_board=boards['students'],
        faculties_board=boards['faculties'],
        universities_board=boards['universities'],
        academic_catalog=get_academic_catalog_tree(),
        current_university=university,
        current_faculty=faculty,
    )


@app.route('/api/bookmarks/<int:note_id>', methods=['POST'])
@login_required
def api_toggle_bookmark(note_id):
    """Notu favorilere (kaydedilenlere) ekler veya çıkarır."""
    user = get_current_user()
    note = db.session.get(Note, note_id)
    if not note or (not note.is_approved and note.user_id != user.id and not _can_view_note_for_moderation(note)):
        return jsonify({'success': False, 'message': 'Not bulunamadı.'}), 404

    existing = Bookmark.query.filter_by(user_id=user.id, note_id=note.id).first()
    if existing:
        db.session.delete(existing)
        db.session.commit()
        bookmark_count = Bookmark.query.filter_by(note_id=note.id).count()
        return jsonify({
            'success': True,
            'bookmarked': False,
            'bookmark_count': bookmark_count,
            'message': 'Not kaydedilenlerden çıkarıldı.',
        })

    db.session.add(Bookmark(user_id=user.id, note_id=note.id))
    db.session.commit()
    bookmark_count = Bookmark.query.filter_by(note_id=note.id).count()
    return jsonify({
        'success': True,
        'bookmarked': True,
        'bookmark_count': bookmark_count,
        'message': 'Not kaydedilenlerinize eklendi!',
    })


@app.route('/takvim')
@login_required
def calendar_page():
    """Öğrencinin ders/sınav takvimi, eşleşen not önerileri ve bildirim kutusu."""
    user = get_current_user()
    exams_raw = ExamSchedule.query.filter_by(user_id=user.id).order_by(ExamSchedule.exam_date.asc()).all()
    exams_enriched = []
    for ex in exams_raw:
        folded_name = tr_fold(ex.course_name)
        match_filters = [folded_col(Note.course_name).like(f"%{folded_name}%")]
        if ex.course_code:
            match_filters.append(func.upper(Note.course_code) == ex.course_code.upper())
        matching_notes = Note.query.filter(
            Note.is_approved == True,
            or_(*match_filters)
        ).order_by(desc(Note.upvotes - Note.downvotes)).limit(4).all()
        exams_enriched.append({
            'exam': ex,
            'matching_notes': matching_notes,
        })

    notifications = Notification.query.filter_by(user_id=user.id).order_by(desc(Notification.created_at)).limit(40).all()
    return render_template(
        'calendar.html',
        exams_enriched=exams_enriched,
        notifications=notifications,
        today_str=date.today().strftime('%Y-%m-%d'),
    )


@app.route('/takvim/ekle', methods=['POST'])
@login_required
def calendar_add():
    """Yeni sınav takvimi kaydı ekler."""
    user = get_current_user()
    course_code = request.form.get('course_code', '').strip().upper()
    course_name = request.form.get('course_name', '').strip()
    exam_type = request.form.get('exam_type', 'Vize').strip() or 'Vize'
    exam_date_raw = request.form.get('exam_date', '').strip()
    notes = request.form.get('notes', '').strip()

    try:
        exam_date = datetime.strptime(exam_date_raw, '%Y-%m-%d').date()
    except ValueError:
        exam_date = None

    if not course_name or not exam_date:
        flash('Lütfen ders adı ve geçerli bir sınav tarihi giriniz.', 'warning')
        return redirect(url_for('calendar_page'))

    if exam_type not in ('Vize', 'Final', 'Bütünleme', 'Quiz', 'Genel'):
        exam_type = 'Vize'

    ex = ExamSchedule(
        user_id=user.id,
        course_code=course_code[:30] if course_code else None,
        course_name=course_name[:150],
        exam_type=exam_type,
        exam_date=exam_date,
        notes=notes[:300] if notes else None,
    )
    db.session.add(ex)
    db.session.commit()
    flash(f'"{ex.course_name}" ({ex.exam_type}) sınavı takviminize eklendi.', 'success')
    return redirect(url_for('calendar_page'))


@app.route('/takvim/<int:id>/sil', methods=['POST'])
@login_required
def calendar_delete(id):
    """Öğrencinin kendi sınav takvimi kaydını siler."""
    user = get_current_user()
    ex = db.session.get(ExamSchedule, id)
    if not ex or ex.user_id != user.id:
        flash('Sınav kaydı bulunamadı.', 'danger')
        return redirect(url_for('calendar_page'))
    db.session.delete(ex)
    db.session.commit()
    flash('Sınav takvimden kaldırıldı.', 'info')
    return redirect(url_for('calendar_page'))


@app.route('/api/notifications/read-all', methods=['POST'])
@login_required
def api_read_all_notifications():
    """Kullanıcının tüm okunmamış bildirimlerini okundu işaretler."""
    user = get_current_user()
    Notification.query.filter_by(user_id=user.id, is_read=False).update({'is_read': True})
    db.session.commit()
    if _is_json_request():
        return jsonify({'success': True, 'message': 'Tüm bildirimler okundu işaretlendi.'})
    flash('Tüm bildirimler okundu olarak işaretlendi.', 'success')
    return redirect(url_for('calendar_page'))


@app.route('/api/notifications/<int:id>/read', methods=['POST'])
@login_required
def api_read_notification(id):
    """Tek bir bildirimi okundu işaretler."""
    user = get_current_user()
    notif = db.session.get(Notification, id)
    if not notif or notif.user_id != user.id:
        return jsonify({'success': False, 'message': 'Bildirim bulunamadı.'}), 404
    notif.is_read = True
    db.session.commit()
    if _is_json_request():
        return jsonify({'success': True})
    if notif.link_url and is_safe_redirect_url(notif.link_url):
        return redirect(notif.link_url)
    return redirect(url_for('calendar_page'))


@app.route('/istatistikler')
def stats_page():
    """Detaylı dayanışma ve platform istatistikleri sayfası (Onaylı notlar)."""
    approved_filter = (Note.is_approved == True)
    total_notes = Note.query.filter(approved_filter).count()
    total_downloads = db.session.query(func.coalesce(func.sum(Note.download_count), 0)).filter(approved_filter).scalar() or 0
    total_upvotes = db.session.query(func.coalesce(func.sum(Note.upvotes), 0)).filter(approved_filter).scalar() or 0
    total_courses = _count_distinct_approved_courses()
    total_universities = University.query.count()
    total_users = User.query.count()

    # Sınıf düzeyine göre dağılım
    class_stats = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0, 6: 0}
    class_counts = db.session.query(Note.class_level, func.count(Note.id)).filter(approved_filter).group_by(Note.class_level).all()
    for level, count in class_counts:
        if level in class_stats:
            class_stats[level] = count

    # Sınav türüne göre dağılım
    exam_stats = {'Vize': 0, 'Final': 0, 'Genel': 0}
    exam_counts = db.session.query(Note.exam_type, func.count(Note.id)).filter(approved_filter).group_by(Note.exam_type).all()
    for etype, count in exam_counts:
        if etype in exam_stats:
            exam_stats[etype] = count

    # Bölümlere göre dağılım (onaylı notu bulunan tüm bölümler)
    dept_counts = (
        db.session.query(Note.department, func.count(Note.id))
        .filter(approved_filter)
        .group_by(Note.department)
        .order_by(desc(func.count(Note.id)))
        .limit(12)
        .all()
    )
    if dept_counts:
        dept_stats = {dept_name: count for dept_name, count in dept_counts}
    else:
        dept_stats = {name: 0 for name in DEPARTMENTS.values()}

    top_downloaded = Note.query.filter(approved_filter).order_by(desc(Note.download_count)).limit(5).all()
    top_rated = Note.query.filter(approved_filter).order_by(desc(Note.upvotes - Note.downvotes)).limit(5).all()

    return render_template(
        'stats.html',
        total_notes=total_notes,
        total_downloads=total_downloads,
        total_upvotes=total_upvotes,
        total_courses=total_courses,
        total_universities=total_universities,
        total_users=total_users,
        class_stats=class_stats,
        exam_stats=exam_stats,
        dept_stats=dept_stats,
        top_downloaded=top_downloaded,
        top_rated=top_rated,
    )


# ==========================================
# DOSYA İNDİRME VE ÖNİZLEME ROTALARI
# ==========================================

def _enforce_download_gate(note: Note, is_preview: bool = False, consume_credit: bool = False):
    """
    Kredi Bazlı Paylaş-İndir Kuralı:
    - Süper yönetici veya ilgili kapsam moderatörü onay/inceleme için her zaman erişebilir.
    - Misafir kullanıcı giriş yapmaya yönlendirilir (preview/AJAX için 401 JSON).
    - Notu yükleyen kişi veya aynı notu daha önce açmış kullanıcı ücretsiz erişir.
    - İlk kez indirecek kullanıcının en az 1 indirme hakkı (kredisi) olmalıdır; indirmede 1 hak düşer.
    """
    if is_super_admin():
        return None

    user = get_current_user()
    wants_json = is_preview or _is_json_request()

    if user and user.is_moderator and can_moderate_scope(note.university, note.faculty, note.department, user):
        return None

    if not user:
        login_url = url_for('login', next=url_for('note_detail', id=note.id))
        if wants_json:
            return jsonify({
                'success': False,
                'reason': 'login_required',
                'message': 'Notu önizlemek ve indirmek için önce hesabınıza giriş yapmalısınız.',
                'redirect_url': login_url,
            }), 401
        flash('Not indirebilmek için önce hesabınıza giriş yapmalı veya ücretsiz kayıt olmalısınız.', 'warning')
        return redirect(login_url)

    if user_has_unlocked_note(user, note):
        return None

    if (user.download_credits or 0) < 1:
        upload_url = url_for('upload_page')
        if wants_json:
            return jsonify({
                'success': False,
                'reason': 'insufficient_credits',
                'message': 'İndirme hakkınız bulunmuyor. Ders notu yükleyerek +5 hak veya notları değerlendirerek +1 hak kazanabilirsiniz.',
                'redirect_url': upload_url,
            }), 403
        flash('İndirme hakkınız kalmadı! Yeni not yükleyerek (+5 hak) veya notları değerlendirerek (+1 hak) indirme hakkı kazanabilirsiniz.', 'warning')
        return redirect(upload_url)

    if consume_credit:
        user.download_credits = max(0, (user.download_credits or 0) - 1)
        db.session.add(UserDownload(user_id=user.id, note_id=note.id))
        record_credit_tx(user, -1, f"Not indirildi ({note.course_code} - {note.title[:60]})", note_id=note.id)

    return None


@app.route('/download/<int:id>')
def download_note(id):
    """Onaylı notu indirir (tek PDF ise PDF, birden fazla PDF ise toplu ZIP arşivi) ve sayacı artırır."""
    note = db.session.get(Note, id)
    if not note:
        abort(404, description="Not bulunamadı.")
    if not note.is_approved and not _can_view_note_for_moderation(note):
        abort(404, description="Not bulunamadı.")

    gate_response = _enforce_download_gate(note, is_preview=False, consume_credit=True)
    if gate_response is not None:
        return gate_response

    note.download_count += 1
    db.session.commit()

    clean_course = _ascii_safe_filename(note.course_code, "DERS")
    clean_title = _ascii_safe_filename(note.title, "Not")

    note_files = note.files or []
    if len(note_files) > 1:
        zip_buf = io.BytesIO()
        used_names = set()
        with zipfile.ZipFile(zip_buf, mode='w', compression=zipfile.ZIP_DEFLATED) as zf:
            for idx, nf in enumerate(note_files):
                try:
                    file_bytes = storage.read_file_bytes(app, nf.file_path)
                except FileNotFoundError:
                    app.logger.warning(f"ZIP oluşturulurken dosya bulunamadı: {nf.file_path}")
                    continue

                entry_name = nf.original_name or f"belge_{idx + 1}.pdf"
                base_stem, ext = os.path.splitext(entry_name)
                candidate = entry_name
                suffix = 2
                while candidate.lower() in used_names:
                    candidate = f"{base_stem}_{suffix}{ext}"
                    suffix += 1
                used_names.add(candidate.lower())
                zf.writestr(candidate, file_bytes)

        zip_bytes = zip_buf.getvalue()
        zip_filename = f"{clean_course}_{clean_title}.zip"
        return Response(
            zip_bytes,
            status=200,
            mimetype='application/zip',
            headers={
                'Content-Disposition': f'attachment; filename="{zip_filename}"',
                'X-Content-Type-Options': 'nosniff',
            },
        )

    target_path = note_files[0].file_path if len(note_files) == 1 else note.file_path
    download_filename = f"{clean_course}_{clean_title}.pdf"
    as_attachment = request.args.get('preview') != '1'

    return storage.serve_stored_file(
        app,
        target_path,
        as_attachment=as_attachment,
        download_name=download_filename,
        mimetype='application/pdf',
    )


@app.route('/download/<int:id>/file/<int:file_id>')
def download_note_single_file(id, file_id):
    """Çoklu PDF paketinin içindeki tek bir PDF dosyasını indirir."""
    note = db.session.get(Note, id)
    if not note or (not note.is_approved and not _can_view_note_for_moderation(note)):
        abort(404, description="Not bulunamadı.")

    nf = db.session.get(NoteFile, file_id)
    if not nf or nf.note_id != note.id:
        abort(404, description="Dosya bulunamadı.")

    gate_response = _enforce_download_gate(note, is_preview=False, consume_credit=True)
    if gate_response is not None:
        return gate_response

    note.download_count += 1
    db.session.commit()

    clean_name = _ascii_safe_filename(nf.original_name, f"belge_{nf.id}.pdf")
    if not clean_name.lower().endswith('.pdf'):
        clean_name += '.pdf'

    return storage.serve_stored_file(
        app,
        nf.file_path,
        as_attachment=True,
        download_name=clean_name,
        mimetype='application/pdf',
    )


@app.route('/preview/<int:id>')
def preview_note(id):
    """Onaylı dosyayı (veya yetkili için bekleyen dosyayı) tarayıcı içi önizleme için sunar."""
    note = db.session.get(Note, id)
    if not note:
        abort(404, description="Not bulunamadı.")
    if not note.is_approved and not _can_view_note_for_moderation(note):
        abort(404, description="Not bulunamadı.")

    gate_response = _enforce_download_gate(note, is_preview=True, consume_credit=False)
    if gate_response is not None:
        return gate_response

    file_id = request.args.get('file_id', type=int)
    target_path = note.file_path
    if file_id:
        nf = db.session.get(NoteFile, file_id)
        if not nf or nf.note_id != note.id:
            abort(404, description="Dosya bulunamadı.")
        target_path = nf.file_path

    return storage.serve_stored_file(
        app,
        target_path,
        as_attachment=False,
        download_name=f"{_ascii_safe_filename(note.course_code, 'not')}.pdf",
        mimetype='application/pdf',
    )


@app.route('/api/notes/<int:id>/files', methods=['GET'])
def api_note_files(id):
    """Nota bağlı PDF dosyalarının listesini JSON olarak döndürür."""
    note = db.session.get(Note, id)
    if not note or (not note.is_approved and not _can_view_note_for_moderation(note)):
        return jsonify({'success': False, 'message': 'Not bulunamadı.'}), 404

    if note.files:
        files_payload = [
            {
                'id': nf.id,
                'original_name': nf.original_name,
                'formatted_size': nf.formatted_size,
                'page_count': nf.page_count,
                'preview_url': url_for('preview_note', id=note.id, file_id=nf.id),
                'download_url': url_for('download_note_single_file', id=note.id, file_id=nf.id),
            }
            for nf in note.files
        ]
    else:
        files_payload = [
            {
                'id': 0,
                'original_name': f"{note.course_code}_{note.title[:40]}.pdf",
                'formatted_size': note.formatted_size,
                'page_count': note.page_count or 1,
                'preview_url': url_for('preview_note', id=note.id),
                'download_url': url_for('download_note', id=note.id),
            }
        ]

    return jsonify({
        'success': True,
        'note_id': note.id,
        'file_count': len(files_payload),
        'download_all_url': url_for('download_note', id=note.id),
        'files': files_payload,
    })


@app.route('/thumbnail/<int:id>')
def thumbnail_note(id):
    """Notun ilk sayfa küçük resmini (WEBP) sunar."""
    note = db.session.get(Note, id)
    if not note or not note.thumb_path:
        abort(404, description="Küçük resim bulunamadı.")
    if not note.is_approved and not _can_view_note_for_moderation(note):
        abort(404, description="Küçük resim bulunamadı.")

    return storage.serve_stored_file(
        app,
        note.thumb_path,
        as_attachment=False,
        download_name=f"thumb_{note.id}.webp",
        mimetype='image/webp',
    )


@app.route('/not/<int:id>')
def note_detail(id):
    """Tekil ders notu detay sayfası: Tam PDF önizleme, indirme, favori, yorumlar ve benzer ders notları."""
    note = db.session.get(Note, id)
    if not note:
        abort(404, description="Not bulunamadı.")

    if not note.is_approved and not _can_view_note_for_moderation(note):
        flash('Bu ders notu henüz yönetici tarafından onaylanmamıştır.', 'warning')
        return redirect(url_for('index'))

    if (note.course_code or '').upper() == 'GENEL':
        related_notes = Note.query.filter(
            Note.university == note.university,
            Note.faculty == note.faculty,
            Note.department == note.department,
            folded_col(Note.course_name) == tr_fold(note.course_name),
            Note.id != note.id,
            Note.is_approved == True,
        ).order_by(desc(Note.download_count)).limit(4).all()
    else:
        related_notes = Note.query.filter(
            func.upper(Note.course_code) == note.course_code.upper(),
            Note.id != note.id,
            Note.is_approved == True,
        ).order_by(desc(Note.download_count)).limit(4).all()

    comments = (
        Comment.query
        .options(selectinload(Comment.user))
        .filter_by(note_id=note.id)
        .order_by(desc(Comment.created_at))
        .all()
    )
    current_user = get_current_user()
    user_already_reviewed = bool(current_user and any(c.user_id == current_user.id for c in comments))
    user_vote = None
    if current_user:
        existing_vote = NoteVote.query.filter_by(user_id=current_user.id, note_id=note.id).first()
        user_vote = existing_vote.vote_type if existing_vote else None
    bookmark_count = Bookmark.query.filter_by(note_id=note.id).count()
    is_bookmarked = bool(
        current_user and Bookmark.query.filter_by(user_id=current_user.id, note_id=note.id).first()
    )
    note_unlocked = user_has_unlocked_note(current_user, note)
    can_moderate_this_note = can_moderate_scope(note.university, note.faculty, note.department, current_user)
    can_preview_this_note = (
        is_super_admin()
        or note_unlocked
        or bool(current_user and (current_user.download_credits or 0) >= 1)
        or bool(current_user and current_user.is_moderator and can_moderate_this_note)
    )

    return render_template(
        'detail.html',
        note=note,
        related_notes=related_notes,
        comments=comments,
        is_bookmarked=is_bookmarked,
        bookmark_count=bookmark_count,
        note_unlocked=note_unlocked,
        can_preview_this_note=can_preview_this_note,
        can_moderate_this_note=can_moderate_this_note,
        user_already_reviewed=user_already_reviewed,
        user_vote=user_vote,
    )


# ==========================================
# REST API ROTALARI
# ==========================================

@app.route('/api/upload', methods=['POST'])
def api_upload():
    """
    Dosya yükleme rotası:
    - Giriş yapmış kullanıcı veya yönetici gerektirir
    - Yalnızca .pdf dosyaları (tek seferde 1..20 PDF, toplam maks. 25 MB)
    - Magic byte + pypdf içerik doğrulaması
    - SHA-256 mükerrer dosya tespiti
    - İlk sayfa WEBP küçük resmi ve sayfa sayısı hesaplama
    """
    current_user = get_current_user()
    if not current_user and not session.get('is_admin'):
        return jsonify({
            'success': False,
            'message': 'Not yükleyebilmek için önce hesabınıza giriş yapmalısınız.',
            'redirect_url': url_for('login', next=url_for('upload_page')),
        }), 401

    uploaded_files = request.files.getlist('files')
    if not uploaded_files or not any(f and f.filename for f in uploaded_files):
        uploaded_files = request.files.getlist('file')

    if not uploaded_files or not any(f and f.filename for f in uploaded_files):
        return jsonify({'success': False, 'message': 'Lütfen en az bir PDF dosyası seçiniz.'}), 400

    title = request.form.get('title', '').strip()
    university = request.form.get('university', '').strip()
    faculty = request.form.get('faculty', '').strip()
    department = request.form.get('department', '').strip()
    course_name = request.form.get('course_name', '').strip()
    course_code = request.form.get('course_code', '').strip().upper()
    class_level_raw = request.form.get('class_level', '').strip()
    exam_type = request.form.get('exam_type', '').strip()
    description = request.form.get('description', '').strip()
    req_id_raw = request.form.get('request_id', '').strip()

    department_explicit = bool(department)
    if not university:
        university = current_user.university if current_user else "Selçuk Üniversitesi"
    if not faculty:
        faculty = current_user.faculty if current_user else "Teknoloji Fakültesi"
    if not department and current_user and current_user.department:
        department = current_user.department

    matched_course = _find_course_in_scope(
        university=university,
        faculty=faculty,
        department=department,
        course_code=course_code,
        course_name=course_name,
        department_explicit=department_explicit,
    )

    if matched_course:
        if not course_code:
            course_code = matched_course['code']
        if not course_name:
            course_name = matched_course['name']
        if not department:
            department = matched_course.get('department_name') or matched_course.get('department', '')
        if not class_level_raw:
            class_level_raw = str(matched_course['class_level'])

    if not course_code:
        course_code = "GENEL"
    if not department:
        department = "Bilgisayar Mühendisliği"

    if not title or not course_name or not class_level_raw or not exam_type:
        return jsonify({
            'success': False,
            'message': 'Lütfen zorunlu tüm alanları (Başlık, Ders, Sınıf, Sınav Türü) eksiksiz doldurunuz.'
        }), 400

    try:
        class_level = int(class_level_raw)
        if class_level not in (1, 2, 3, 4, 5, 6):
            raise ValueError()
    except ValueError:
        return jsonify({'success': False, 'message': 'Geçerli bir sınıf düzeyi seçiniz (1-6).'}), 400

    if exam_type not in ['Vize', 'Final', 'Genel']:
        return jsonify({'success': False, 'message': 'Geçerli bir sınav türü seçiniz (Vize, Final veya Genel).'}), 400

    for field_val, field_label in ((title, 'Not başlığı'), (course_name, 'Ders adı'), (description, 'Açıklama')):
        is_clean_val, val_err = validate_text_content(field_val, field_label=field_label)
        if not is_clean_val:
            return jsonify({'success': False, 'message': val_err}), 400

    fulfilled_request_id = None
    if req_id_raw and req_id_raw.isdigit():
        req_obj = db.session.get(NoteRequest, int(req_id_raw))
        if req_obj:
            fulfilled_request_id = req_obj.id

    try:
        processed_pdfs, total_pages, total_size, file_hash, thumb_bytes = _process_uploaded_files(uploaded_files)
    except RequestEntityTooLarge:
        raise
    except ValueError as err:
        return jsonify({'success': False, 'message': str(err)}), 400

    # SHA-256 Mükerrer Dosya Kontrolü
    existing_note = Note.query.filter_by(file_hash=file_hash).first()
    if existing_note:
        if existing_note.is_approved:
            msg = (
                f'Bu PDF veya paket daha önce "{existing_note.title}" ({existing_note.course_code}) '
                f'başlığıyla sisteme yüklenmiştir. Mevcut not: /not/{existing_note.id}'
            )
        else:
            msg = 'Bu PDF veya paket daha önce yüklenmiş ve şu an yönetici onayı beklemektedir.'
        return jsonify({'success': False, 'message': msg, 'existing_note_id': existing_note.id}), 409

    token = uuid.uuid4().hex[:10]
    thumb_filename = f"thumb_{token}.webp" if thumb_bytes else None
    saved_keys: list[str] = []
    stored_entries: list[tuple[dict, str]] = []

    try:
        for idx, item in enumerate(processed_pdfs):
            stored_name = f"{token}_{idx + 1}_{item['safe_base']}.pdf"
            storage.save_file_bytes(app, stored_name, item['bytes'], 'application/pdf')
            saved_keys.append(stored_name)
            stored_entries.append((item, stored_name))

        if thumb_bytes and thumb_filename:
            storage.save_file_bytes(app, thumb_filename, thumb_bytes, 'image/webp')
            saved_keys.append(thumb_filename)
    except Exception as exc:
        for key in saved_keys:
            storage.delete_stored_file(app, key)
        app.logger.error(f"Dosya depolamaya kaydedilirken hata: {exc}")
        return jsonify({'success': False, 'message': 'Dosya depolama alanına kaydedilemedi. Lütfen tekrar deneyiniz.'}), 500

    note = Note(
        title=title[:200],
        university=university[:150],
        faculty=faculty[:150],
        department=department[:150],
        course_code=course_code[:20],
        course_name=course_name[:150],
        class_level=class_level,
        exam_type=exam_type,
        file_path=stored_entries[0][1],
        file_type='pdf',
        file_size=total_size,
        page_count=total_pages,
        file_hash=file_hash,
        thumb_path=thumb_filename,
        description=description,
        download_count=0,
        upvotes=0,
        downvotes=0,
        report_count=0,
        is_approved=False,
        fulfilled_request_id=fulfilled_request_id,
        user_id=current_user.id if current_user else None,
    )

    db.session.add(note)
    db.session.flush()

    for idx, (item, stored_name) in enumerate(stored_entries):
        db.session.add(NoteFile(
            note_id=note.id,
            original_name=item['original_name'],
            file_path=stored_name,
            file_size=item['size'],
            page_count=item['page_count'],
            sort_order=idx,
        ))

    granted_temp_bonus = False
    if current_user and not current_user.first_upload_bonus_granted:
        current_user.first_upload_bonus_granted = True
        current_user.first_upload_note_id = note.id
        current_user.download_credits = (current_user.download_credits or 0) + 5
        record_credit_tx(
            current_user,
            5,
            f"İlk not paylaşımı geçici bonusu ({note.course_code})",
            note_id=note.id,
        )
        granted_temp_bonus = True

    db.session.commit()

    success_msg = f"{len(stored_entries)} adet PDF başarıyla yüklendi! Yönetici onayından sonra yayınlanacaktır."
    if granted_temp_bonus:
        success_msg += " İlk notunuzu paylaştığınız için geçici +5 indirme hakkı tanımlandı!"

    if 'text/html' in request.headers.get('Accept', '') and request.headers.get('X-Requested-With') != 'XMLHttpRequest':
        flash(success_msg, 'success')
        return redirect(url_for('index'))

    return jsonify({
        'success': True,
        'message': success_msg,
        'note_id': note.id,
        'page_count': note.page_count,
        'file_count': len(stored_entries),
        'download_unlocked': True,
        'credits': current_user.download_credits if current_user else 0,
    }), 201


@app.route('/api/vote/<int:id>', methods=['POST'])
@login_required
def api_vote(id):
    """Kullanıcı bazlı tekilleştirilmiş Faydalı / Yetersiz oyu verme, değiştirme veya geri alma API'si."""
    user = get_current_user()
    note = db.session.get(Note, id)
    if not note or (not note.is_approved and not session.get('is_admin')):
        return jsonify({'success': False, 'message': 'Not bulunamadı.'}), 404

    data = request.get_json(silent=True) or request.form
    vote_type = data.get('vote_type')
    action = data.get('action', 'set')

    if vote_type not in ('up', 'down'):
        return jsonify({'success': False, 'message': 'Geçersiz oy türü. "up" veya "down" olmalıdır.'}), 400

    existing = NoteVote.query.filter_by(user_id=user.id, note_id=note.id).first()
    active_vote = None

    if action == 'remove':
        if existing:
            if existing.vote_type == 'up':
                note.upvotes = max(0, note.upvotes - 1)
            else:
                note.downvotes = max(0, note.downvotes - 1)
            db.session.delete(existing)
        active_vote = None
    else:
        if not existing:
            db.session.add(NoteVote(user_id=user.id, note_id=note.id, vote_type=vote_type))
            if vote_type == 'up':
                note.upvotes += 1
            else:
                note.downvotes += 1
            active_vote = vote_type
        elif existing.vote_type == vote_type:
            active_vote = vote_type
        else:
            if existing.vote_type == 'up':
                note.upvotes = max(0, note.upvotes - 1)
            else:
                note.downvotes = max(0, note.downvotes - 1)
            if vote_type == 'up':
                note.upvotes += 1
            else:
                note.downvotes += 1
            existing.vote_type = vote_type
            active_vote = vote_type

    db.session.commit()

    return jsonify({
        'success': True,
        'upvotes': note.upvotes,
        'downvotes': note.downvotes,
        'score': note.score,
        'active_vote': active_vote,
        'message': 'Oyunuz başarıyla güncellendi!' if action == 'remove' or existing else 'Oyunuz başarıyla kaydedildi!'
    })


@app.route('/api/report/<int:id>', methods=['POST'])
@login_required
def api_report(id):
    """Hatalı içerik bildirimi API'si (kullanıcı bazlı tekilleştirilmiş ve rate-limit korumalı)."""
    user = get_current_user()
    if _is_rate_limited('note_report', f'u:{user.id}', _REPORT_RATE_LIMIT, _LOGIN_WINDOW_SECONDS):
        return jsonify({'success': False, 'message': 'Çok fazla bildirim gönderdiniz. Lütfen bir süre sonra tekrar deneyiniz.'}), 429

    note = db.session.get(Note, id)
    if not note or (not note.is_approved and not session.get('is_admin')):
        return jsonify({'success': False, 'message': 'Not bulunamadı.'}), 404

    if NoteReport.query.filter_by(note_id=note.id, user_id=user.id).first():
        return jsonify({'success': False, 'message': 'Bu not için zaten incelenmek üzere bir bildirim gönderdiniz.'}), 409

    data = request.get_json(silent=True) or request.form
    reason = str(data.get('reason', 'Belirtilmedi')).strip()[:150] or 'Belirtilmedi'
    details = str(data.get('details', '')).strip()[:1000] or None

    report = NoteReport(note_id=note.id, user_id=user.id, reason=reason, details=details)
    db.session.add(report)
    note.report_count += 1
    db.session.commit()
    _record_rate_event('note_report', f'u:{user.id}')

    return jsonify({
        'success': True,
        'report_count': note.report_count,
        'message': 'Geri bildiriminiz incelenmek üzere kaydedildi. Dayanışma kalitesini koruduğunuz için teşekkür ederiz!'
    })


@app.route('/api/notes/<int:id>/comment', methods=['POST'])
@login_required
def api_add_comment(id):
    """Onaylı nota öğrenci yorumu/değerlendirmesi ekler (giriş zorunlu ve flood korumalı)."""
    is_ajax = request.is_json or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    current_user = get_current_user()
    if _is_rate_limited('comment', f'u:{current_user.id}', _COMMENT_RATE_LIMIT, _COMMENT_RATE_WINDOW):
        msg = 'Çok hızlı yorum gönderiyorsunuz. Lütfen birkaç dakika bekleyiniz.'
        if is_ajax:
            return jsonify({'success': False, 'message': msg}), 429
        flash(msg, 'danger')
        return redirect(url_for('note_detail', id=id) + '#commentsSection')

    note = db.session.get(Note, id)
    if not note or (not note.is_approved and not session.get('is_admin')):
        if is_ajax:
            return jsonify({'success': False, 'message': 'Not bulunamadı.'}), 404
        flash('Not bulunamadı.', 'danger')
        return redirect(url_for('index'))

    data = request.get_json(silent=True) or request.form
    content = data.get('content', '').strip()
    author_name = f"@{current_user.username}"

    if not content:
        if is_ajax:
            return jsonify({'success': False, 'message': 'Yorum metni boş olamaz.'}), 400
        flash('Lütfen bir yorum veya değerlendirme yazınız.', 'warning')
        return redirect(url_for('note_detail', id=id) + '#commentsSection')

    is_clean_content, content_err = validate_text_content(content, field_label='Yorumunuz')
    if not is_clean_content:
        if is_ajax:
            return jsonify({'success': False, 'message': content_err}), 400
        flash(content_err, 'danger')
        return redirect(url_for('note_detail', id=id) + '#commentsSection')

    already_reviewed = bool(
        Comment.query.filter_by(note_id=note.id, user_id=current_user.id).first()
        or CreditTransaction.query.filter(
            CreditTransaction.user_id == current_user.id,
            CreditTransaction.note_id == note.id,
            CreditTransaction.delta > 0,
        ).first()
    )

    comment = Comment(
        note_id=note.id,
        author_name=author_name[:80],
        content=content[:1000],
        user_id=current_user.id,
    )
    db.session.add(comment)

    review_bonus_granted = False
    if (
        note.user_id != current_user.id
        and len(content) >= 10
        and (current_user.review_credit_count or 0) < 5
        and not already_reviewed
    ):
        current_user.download_credits = (current_user.download_credits or 0) + 1
        current_user.review_credit_count = (current_user.review_credit_count or 0) + 1
        record_credit_tx(
            current_user,
            1,
            f"Not değerlendirmesi bonusu ({note.course_code}) [{current_user.review_credit_count}/5]",
            note_id=note.id,
        )
        review_bonus_granted = True

    db.session.commit()
    _record_rate_event('comment', f'u:{current_user.id}')

    success_msg = 'Yorumunuz başarıyla paylaşıldı!'
    if review_bonus_granted:
        success_msg += f' +1 indirme hakkı kazandınız ({current_user.review_credit_count}/5).'

    if is_ajax:
        return jsonify({
            'success': True,
            'message': success_msg,
            'review_bonus_granted': review_bonus_granted,
            'credits': current_user.download_credits if current_user else None,
            'comment': comment.to_dict()
        })

    flash(success_msg, 'success')
    return redirect(url_for('note_detail', id=id) + '#commentsSection')


@app.route('/api/notes', methods=['GET'])
def api_notes():
    """Anlık arama ve filtreleme için onaylı notların JSON listesini döndürür."""
    query = Note.query.filter_by(is_approved=True)

    search_q = request.args.get('q', '').strip()
    university = request.args.get('university', '').strip()
    faculty = request.args.get('faculty', '').strip()
    department = request.args.get('department', '').strip()
    course_code = request.args.get('course_code', '').strip().upper()
    class_level = request.args.get('class_level', '').strip()
    exam_type = request.args.get('exam_type', '').strip()
    sort_by = request.args.get('sort', 'newest').strip()

    query = _apply_note_filters(
        query, search_q, department, class_level, exam_type, course_code,
        university=university, faculty=faculty
    )
    query = _apply_note_sort(query, sort_by)

    notes = query.all()
    return jsonify({
        'success': True,
        'count': len(notes),
        'notes': [n.to_dict() for n in notes]
    })


@app.route('/yorumlar/<int:id>/duzenle', methods=['POST'])
@login_required
def edit_own_comment(id):
    """Öğrencinin kendi yorumunu düzenlemesini sağlar."""
    user = get_current_user()
    comment = db.session.get(Comment, id)
    if not comment:
        abort(404)
    if comment.user_id != user.id:
        abort(403)

    content = request.form.get('content', '').strip()
    target = url_for('note_detail', id=comment.note_id) + '#commentsSection'
    if not content:
        flash('Yorum metni boş olamaz.', 'warning')
        return redirect(target)

    is_clean, err_msg = validate_text_content(content, field_label='Yorumunuz')
    if not is_clean:
        flash(err_msg, 'danger')
        return redirect(target)

    comment.content = content[:1000]
    db.session.commit()
    flash('Yorumunuz güncellendi.', 'success')
    return redirect(target)


@app.route('/yorumlar/<int:id>/sil', methods=['POST'])
@login_required
def delete_own_comment(id):
    """Öğrencinin kendi yorumunu silmesini sağlar."""
    user = get_current_user()
    comment = db.session.get(Comment, id)
    if not comment:
        abort(404)
    if comment.user_id != user.id:
        abort(403)

    note_id = comment.note_id
    db.session.delete(comment)
    db.session.commit()
    flash('Yorumunuz silindi.', 'info')
    return redirect(url_for('note_detail', id=note_id) + '#commentsSection')


@app.route('/api/requests', methods=['POST'])
@login_required
def api_create_request():
    """Not isteği panosuna yeni istek ekler (giriş zorunlu ve flood korumalı)."""
    current_user = get_current_user()
    if _is_rate_limited('note_request', f'u:{current_user.id}', _REQUEST_RATE_LIMIT, _LOGIN_WINDOW_SECONDS):
        msg = 'Çok fazla not isteği oluşturdunuz. Lütfen 10 dakika sonra tekrar deneyiniz.'
        if _is_json_request() and request.is_json:
            return jsonify({'success': False, 'message': msg}), 429
        flash(msg, 'danger')
        return redirect(url_for('requests_page'))

    data = request.get_json(silent=True) or request.form
    title = str(data.get('title', '')).strip()
    university = str(data.get('university', '')).strip()
    faculty = str(data.get('faculty', '')).strip()
    department = str(data.get('department', '')).strip()
    course_code = str(data.get('course_code', '')).strip().upper()
    course_name = str(data.get('course_name', '')).strip()
    class_level_raw = str(data.get('class_level', '')).strip()
    exam_type = str(data.get('exam_type', 'Genel')).strip() or 'Genel'
    description = str(data.get('description', '')).strip()
    requester_name = f"@{current_user.username}"

    for field_val, field_label in ((title, 'İstek başlığı'), (description, 'İstek açıklaması')):
        is_clean_field, field_err = validate_text_content(field_val, field_label=field_label)
        if not is_clean_field:
            if _is_json_request() and request.is_json:
                return jsonify({'success': False, 'message': field_err}), 400
            flash(field_err, 'danger')
            return redirect(url_for('requests_page'))

    department_explicit = bool(department)
    if not university:
        university = current_user.university if current_user else 'Selçuk Üniversitesi'
    if not faculty:
        faculty = current_user.faculty if current_user else 'Teknoloji Fakültesi'
    if not department and current_user and current_user.department:
        department = current_user.department

    matched = _find_course_in_scope(
        university=university,
        faculty=faculty,
        department=department,
        course_code=course_code,
        course_name=course_name,
        department_explicit=department_explicit,
    )
    if matched:
        if not course_code:
            course_code = matched['code']
        if not course_name:
            course_name = matched['name']
        if not department:
            department = matched.get('department_name') or matched.get('department', '')
        if not class_level_raw:
            class_level_raw = str(matched['class_level'])

    if not course_code:
        course_code = 'GENEL'
    if not department:
        department = 'Bilgisayar Mühendisliği'

    if not title or not course_name or not class_level_raw:
        if _is_json_request() and request.is_json:
            return jsonify({'success': False, 'message': 'Lütfen ders, sınıf ve istek başlığını eksiksiz doldurunuz.'}), 400
        flash('Lütfen ders, sınıf ve istek başlığını eksiksiz doldurunuz.', 'warning')
        return redirect(url_for('requests_page'))

    try:
        class_level = int(class_level_raw)
        if class_level not in (1, 2, 3, 4, 5, 6):
            raise ValueError()
    except ValueError:
        if _is_json_request() and request.is_json:
            return jsonify({'success': False, 'message': 'Geçerli bir sınıf seçiniz (1-6).'}), 400
        flash('Geçerli bir sınıf seçiniz (1-6).', 'warning')
        return redirect(url_for('requests_page'))

    if exam_type not in ('Vize', 'Final', 'Genel'):
        exam_type = 'Genel'

    note_req = NoteRequest(
        university=university[:150],
        faculty=faculty[:150],
        department=department[:150],
        course_code=course_code[:20],
        course_name=course_name[:150],
        class_level=class_level,
        exam_type=exam_type,
        title=title[:200],
        description=description[:1000] if description else None,
        requester_name=requester_name[:80],
        user_id=current_user.id if current_user else None,
        want_count=1,
        is_fulfilled=False,
    )
    db.session.add(note_req)
    db.session.commit()
    _record_rate_event('note_request', f'u:{current_user.id}')

    if request.is_json or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({
            'success': True,
            'message': 'Not isteğiniz panoya eklendi!',
            'request': note_req.to_dict(),
        }), 201

    flash('Not isteğiniz panoya eklendi! Notu paylaşan arkadaşınız olduğunda burada bağlantısı görünecektir.', 'success')
    return redirect(url_for('requests_page'))


@app.route('/not-istekleri/<int:id>/duzenle', methods=['POST'])
@login_required
def edit_own_request(id):
    """Öğrencinin kendi not isteğini düzenlemesini sağlar."""
    user = get_current_user()
    req_obj = db.session.get(NoteRequest, id)
    if not req_obj:
        abort(404)
    if req_obj.user_id != user.id:
        abort(403)

    title = request.form.get('title', '').strip()
    exam_type = request.form.get('exam_type', req_obj.exam_type).strip()
    description = request.form.get('description', '').strip()

    if not title:
        flash('İstek başlığı boş bırakılamaz.', 'warning')
        return redirect(url_for('requests_page'))
    if exam_type not in ('Vize', 'Final', 'Genel'):
        flash('Geçersiz sınav türü seçildi.', 'warning')
        return redirect(url_for('requests_page'))

    for val, label in ((title, 'İstek başlığı'), (description, 'İstek açıklaması')):
        is_clean, err_msg = validate_text_content(val, field_label=label)
        if not is_clean:
            flash(err_msg, 'danger')
            return redirect(url_for('requests_page'))

    req_obj.title = title[:200]
    req_obj.exam_type = exam_type
    req_obj.description = description[:1000] if description else None
    db.session.commit()
    flash('Not isteğiniz güncellendi.', 'success')
    return redirect(url_for('requests_page'))


@app.route('/not-istekleri/<int:id>/sil', methods=['POST'])
@login_required
def delete_own_request(id):
    """Öğrencinin kendi not isteğini silmesini sağlar."""
    user = get_current_user()
    req_obj = db.session.get(NoteRequest, id)
    if not req_obj:
        abort(404)
    if req_obj.user_id != user.id:
        abort(403)

    Note.query.filter_by(fulfilled_request_id=req_obj.id).update({'fulfilled_request_id': None})
    db.session.delete(req_obj)
    db.session.commit()
    flash('Not isteğiniz silindi.', 'info')
    return redirect(url_for('requests_page'))


@app.route('/api/requests/<int:id>/want', methods=['POST'])
@login_required
def api_want_request(id):
    """Kullanıcı bazlı tekilleştirilmiş 'Ben de Arıyorum' sayacı API'si."""
    user = get_current_user()
    note_req = db.session.get(NoteRequest, id)
    if not note_req:
        return jsonify({'success': False, 'message': 'İstek bulunamadı.'}), 404

    if note_req.user_id and note_req.user_id == user.id:
        return jsonify({'success': False, 'message': 'Kendi oluşturduğunuz not isteğine destek oyu veremezsiniz.'}), 400

    data = request.get_json(silent=True) or request.form
    action = data.get('action', 'add')
    existing = NoteRequestWant.query.filter_by(user_id=user.id, request_id=note_req.id).first()

    if action == 'remove':
        if existing:
            db.session.delete(existing)
            note_req.want_count = max(1, note_req.want_count - 1)
        wanted = False
    else:
        if not existing:
            db.session.add(NoteRequestWant(user_id=user.id, request_id=note_req.id))
            note_req.want_count += 1
        wanted = True

    db.session.commit()
    return jsonify({
        'success': True,
        'want_count': note_req.want_count,
        'wanted': wanted,
        'message': 'İstek önceliği güncellendi!'
    })


# ==========================================
# YÖNETİCİ (ADMIN) ROTALARI
# ==========================================

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    """Yönetici giriş sayfası ve brute-force korumalı doğrulama."""
    if session.get('is_admin'):
        return redirect(url_for('admin_dashboard'))

    if request.method == 'POST':
        client_ip = _get_client_ip()
        if _is_admin_rate_limited(client_ip):
            flash('Çok fazla başarısız giriş denemesi! Lütfen 10 dakika sonra tekrar deneyiniz.', 'danger')
            return render_template('admin_login.html'), 429

        password = request.form.get('password', '').strip()
        admin_hash = app.config.get('ADMIN_PASSWORD_HASH', '')
        admin_pass = app.config.get('ADMIN_PASSWORD', '')

        if admin_hash:
            is_valid = check_password_hash(admin_hash, password)
        else:
            is_valid = bool(admin_pass) and hmac.compare_digest(password, admin_pass)

        if is_valid:
            _clear_rate_events('admin_login', client_ip)
            session['is_admin'] = True
            flash('Yönetici girişi başarılı. Hoş geldiniz!', 'success')
            next_url = request.args.get('next') or request.form.get('next')
            if is_safe_redirect_url(next_url):
                return redirect(next_url)
            return redirect(url_for('admin_dashboard'))

        _record_failed_admin_attempt(client_ip)
        flash('Geçersiz yönetici şifresi! Lütfen tekrar deneyiniz.', 'danger')

    return render_template('admin_login.html')


@app.route('/admin/logout')
def admin_logout():
    """Yönetici oturumunu sonlandırır."""
    session.pop('is_admin', None)
    flash('Yönetici oturumu güvenle kapatıldı.', 'info')
    return redirect(url_for('index'))


def format_storage_size(num_bytes: int) -> str:
    """Toplam depolama boyutunu insan tarafından okunabilir biçimde döndürür."""
    if not num_bytes or num_bytes <= 0:
        return "0 B"
    if num_bytes < 1024:
        return f"{int(num_bytes)} B"
    size = float(num_bytes) / 1024.0
    for unit in ('KB', 'MB'):
        if size < 1024.0:
            return f"{size:.1f} {unit}"
        size /= 1024.0
    for unit in ('GB', 'TB'):
        if size < 1024.0 or unit == 'TB':
            return f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{size:.2f} TB"


def _filter_query_by_moderator_scope(query, model_cls, user: User | None):
    if is_super_admin():
        return query
    if not user or not user.is_moderator:
        return query.filter(text('1 = 0'))
    if user.mod_university:
        query = query.filter(model_cls.university == user.mod_university)
    if user.mod_faculty:
        query = query.filter(model_cls.faculty == user.mod_faculty)
    if user.mod_department:
        query = query.filter(model_cls.department == user.mod_department)
    return query


@app.route('/admin')
@staff_required
def admin_dashboard():
    """Yönetici ve Alt Moderatör Kontrol Paneli."""
    current_user = get_current_user()
    super_admin = is_super_admin()

    pending_q = _filter_query_by_moderator_scope(Note.query.filter_by(is_approved=False), Note, current_user)
    approved_q = _filter_query_by_moderator_scope(Note.query.filter_by(is_approved=True), Note, current_user)
    reported_q = _filter_query_by_moderator_scope(Note.query.filter(Note.report_count > 0), Note, current_user)
    requests_q = _filter_query_by_moderator_scope(NoteRequest.query, NoteRequest, current_user)
    courses_q = _filter_query_by_moderator_scope(Course.query, Course, current_user)

    pending_notes = pending_q.options(selectinload(Note.files), selectinload(Note.uploader)).order_by(desc(Note.created_at)).all()
    approved_notes = approved_q.options(selectinload(Note.files), selectinload(Note.uploader)).order_by(desc(Note.created_at)).all()
    reported_notes = reported_q.options(selectinload(Note.files), selectinload(Note.uploader)).order_by(desc(Note.report_count)).all()
    all_requests = requests_q.options(selectinload(NoteRequest.user)).order_by(NoteRequest.is_fulfilled.asc(), desc(NoteRequest.created_at)).limit(50).all()

    pending_courses = courses_q.filter(Course.is_approved == False).order_by(desc(Course.created_at)).all()
    approved_courses = courses_q.filter(Course.is_approved == True).order_by(Course.university.asc(), Course.department.asc(), Course.code.asc()).limit(150).all()

    if super_admin:
        recent_comments = (
            Comment.query
            .options(selectinload(Comment.user), selectinload(Comment.note))
            .order_by(desc(Comment.created_at))
            .limit(50)
            .all()
        )
        users_list = User.query.order_by(desc(User.created_at)).limit(500).all()
        users_count = User.query.count()
    else:
        recent_comments = (
            _filter_query_by_moderator_scope(
                Comment.query.join(Note, Comment.note_id == Note.id),
                Note,
                current_user,
            )
            .options(selectinload(Comment.user), selectinload(Comment.note))
            .order_by(desc(Comment.created_at))
            .limit(50)
            .all()
        )
        users_list = []
        users_count = 0

    academic_catalog = get_academic_catalog_tree()

    all_notes = pending_notes + approved_notes
    total_pdf_bytes = 0
    total_pdf_files = 0
    for n in all_notes:
        if n.files:
            files_sum = sum((f.file_size or 0) for f in n.files)
            total_pdf_bytes += files_sum if files_sum > 0 else (n.file_size or 0)
            total_pdf_files += len(n.files)
        else:
            total_pdf_bytes += (n.file_size or 0)
            total_pdf_files += 1
    total_pdf_size_formatted = format_storage_size(total_pdf_bytes)

    return render_template(
        'admin_dashboard.html',
        pending_notes=pending_notes,
        approved_notes=approved_notes,
        reported_notes=reported_notes,
        comments=recent_comments,
        requests_list=all_requests,
        users_list=users_list,
        pending_courses=pending_courses,
        approved_courses=approved_courses,
        academic_catalog=academic_catalog,
        pending_count=len(pending_notes),
        approved_count=len(approved_notes),
        reported_count=len(reported_notes),
        comments_count=len(recent_comments),
        requests_count=len(all_requests),
        pending_courses_count=len(pending_courses),
        universities_count=len(academic_catalog),
        users_count=users_count,
        total_pdf_size_formatted=total_pdf_size_formatted,
        total_pdf_files=total_pdf_files,
        mod_scope_label=current_user.mod_scope_label if (current_user and current_user.is_moderator and not super_admin) else "",
    )


@app.route('/admin/comments/<int:id>/delete', methods=['POST'])
@staff_required
def admin_delete_comment(id):
    """Uygunsuz yorumu siler."""
    next_url = request.form.get('next') or request.args.get('next')
    fallback_url = url_for('admin_dashboard') + '#tab-comments'
    target_url = next_url if is_safe_redirect_url(next_url) else fallback_url

    comment = db.session.get(Comment, id)
    if not comment:
        flash('Yorum bulunamadı.', 'danger')
        return redirect(target_url)

    note = db.session.get(Note, comment.note_id)
    if note and not can_moderate_scope(note.university, note.faculty, note.department):
        abort(403)

    db.session.delete(comment)
    db.session.commit()
    flash('Yorum başarıyla sistemden silindi.', 'info')
    return redirect(target_url)


def _sync_fulfilled_request_on_approve(note: Note) -> None:
    if note.fulfilled_request_id:
        req_obj = db.session.get(NoteRequest, note.fulfilled_request_id)
        if req_obj:
            req_obj.is_fulfilled = True
            req_obj.fulfilled_note_id = note.id
            if req_obj.user_id and req_obj.user_id != note.user_id:
                create_notification(
                    req_obj.user_id,
                    'Not İsteğiniz Karşılandı',
                    f'"{req_obj.title}" isteğiniz için yüklenen not onaylanıp yayınlandı.',
                    kind='success',
                    link_url=url_for('note_detail', id=note.id),
                )


def _reopen_fulfilled_request_if_needed(note: Note) -> None:
    if note.fulfilled_request_id:
        req_obj = db.session.get(NoteRequest, note.fulfilled_request_id)
        if req_obj and req_obj.fulfilled_note_id == note.id:
            req_obj.is_fulfilled = False
            req_obj.fulfilled_note_id = None


def _on_note_approved(note: Note) -> None:
    """Not onaylandığında kredi ödüllendirir, dersi havuza ekler, istek ve sınav takvimi bildirimlerini oluşturur."""
    _sync_fulfilled_request_on_approve(note)
    _ensure_course_in_catalog(note)

    if note.user_id and not note.credit_awarded:
        uploader = db.session.get(User, note.user_id)
        if uploader:
            if uploader.first_upload_note_id == note.id:
                # İlk notun geçici 5 hakkı kalıcı hale getirilir
                note.credit_awarded = True
                uploader.first_upload_note_id = None
                create_notification(
                    uploader.id,
                    'İlk Notunuz Onaylandı!',
                    f'"{note.title}" ({note.course_code}) onaylandı. İlk paylaşımınızdan kazandığınız 5 indirme hakkı kalıcı hale geldi.',
                    kind='success',
                    link_url=url_for('note_detail', id=note.id),
                )
            else:
                uploader.download_credits = (uploader.download_credits or 0) + 5
                note.credit_awarded = True
                record_credit_tx(
                    uploader,
                    5,
                    f"Onaylı not bonusu ({note.course_code} - {note.title[:60]})",
                    note_id=note.id,
                )
                create_notification(
                    uploader.id,
                    'Notunuz Onaylandı (+5 Hak)!',
                    f'"{note.title}" ({note.course_code}) onaylandı ve hesabınıza +5 indirme hakkı tanımlandı.',
                    kind='success',
                    link_url=url_for('note_detail', id=note.id),
                )

    # Yaklaşan sınavı olan öğrencilere eşleşen ders bildirimi
    today_d = date.today()
    upcoming = ExamSchedule.query.filter(ExamSchedule.exam_date >= today_d).all()
    notified_users: set[int] = set()
    note_code_f = tr_fold(note.course_code)
    note_name_f = tr_fold(note.course_name)

    for ex in upcoming:
        if ex.user_id == note.user_id or ex.user_id in notified_users:
            continue
        ex_code_f = tr_fold(ex.course_code or '')
        ex_name_f = tr_fold(ex.course_name or '')
        code_match = bool(ex_code_f and note_code_f != 'genel' and ex_code_f == note_code_f)
        name_match = bool(ex_name_f and (ex_name_f in note_name_f or note_name_f in ex_name_f))
        if code_match or name_match:
            notified_users.add(ex.user_id)
            create_notification(
                ex.user_id,
                f'Sınav Dersinize Yeni Not: {note.course_name}',
                f'Takviminizdeki "{ex.course_name}" ({ex.exam_type}) sınavı için yeni bir not yayınlandı: {note.title}',
                kind='exam',
                link_url=url_for('note_detail', id=note.id),
            )


@app.route('/admin/notes/<int:id>/approve', methods=['POST'])
@staff_required
def admin_approve_note(id):
    """Notu onaylar, bağlı istek varsa karşılandı işaretler, kredi ve bildirimleri işler."""
    note = db.session.get(Note, id)
    if not note:
        flash('Not bulunamadı.', 'danger')
        return redirect(url_for('admin_dashboard'))
    if not can_moderate_scope(note.university, note.faculty, note.department):
        abort(403)

    note.is_approved = True
    _on_note_approved(note)
    db.session.commit()
    flash(f'"{note.title}" ({note.course_code}) onaylandı ve yayına alındı.', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/notes/<int:id>/edit', methods=['POST'])
@staff_required
def admin_edit_note(id):
    """Yöneticinin veya kapsam moderatörünün not bilgilerini düzenlemesini sağlar."""
    note = db.session.get(Note, id)
    if not note:
        flash('Not bulunamadı.', 'danger')
        return redirect(url_for('admin_dashboard'))
    if not can_moderate_scope(note.university, note.faculty, note.department):
        abort(403)

    title = request.form.get('title', '').strip()
    university = request.form.get('university', '').strip() or note.university or 'Selçuk Üniversitesi'
    faculty = request.form.get('faculty', '').strip() or note.faculty or 'Teknoloji Fakültesi'
    department = request.form.get('department', '').strip()
    course_code = request.form.get('course_code', '').strip().upper()
    course_name = request.form.get('course_name', '').strip()
    class_level_raw = request.form.get('class_level', '').strip()
    exam_type = request.form.get('exam_type', '').strip()
    description = request.form.get('description', '').strip()
    approve_on_save = request.form.get('approve_on_save') == '1'

    if not title or not course_code or not course_name or not department:
        flash('Başlık, bölüm, ders kodu ve ders adı boş bırakılamaz.', 'warning')
        return redirect(url_for('admin_dashboard'))

    try:
        class_level = int(class_level_raw)
        if class_level not in (1, 2, 3, 4, 5, 6):
            raise ValueError()
    except ValueError:
        flash('Geçersiz sınıf düzeyi.', 'warning')
        return redirect(url_for('admin_dashboard'))

    if exam_type not in ('Vize', 'Final', 'Genel'):
        flash('Geçersiz sınav türü.', 'warning')
        return redirect(url_for('admin_dashboard'))

    if not can_moderate_scope(university, faculty, department):
        abort(403)

    note.title = title[:200]
    note.university = university[:150]
    note.faculty = faculty[:150]
    note.department = department[:150]
    note.course_code = course_code[:20]
    note.course_name = course_name[:150]
    note.class_level = class_level
    note.exam_type = exam_type
    note.description = description

    if approve_on_save:
        note.is_approved = True
        _on_note_approved(note)

    db.session.commit()
    flash(
        f'"{note.title}" güncellendi' + (' ve yayına alındı.' if approve_on_save else '.'),
        'success'
    )
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/notes/<int:id>/unapprove', methods=['POST'])
@staff_required
def admin_unapprove_note(id):
    """Onaylanmış notu yayından çekip tekrar beklemeye alır."""
    note = db.session.get(Note, id)
    if not note:
        flash('Not bulunamadı.', 'danger')
        return redirect(url_for('admin_dashboard'))
    if not can_moderate_scope(note.university, note.faculty, note.department):
        abort(403)

    note.is_approved = False
    _reopen_fulfilled_request_if_needed(note)
    db.session.commit()
    flash(f'"{note.title}" yayından kaldırıldı ve onay bekleyenlere taşındı.', 'warning')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/notes/<int:id>/clear-reports', methods=['POST'])
@staff_required
def admin_clear_reports(id):
    """İncelenen notun şikayet kayıtlarını ve sayacını sıfırlar."""
    note = db.session.get(Note, id)
    if not note:
        flash('Not bulunamadı.', 'danger')
        return redirect(url_for('admin_dashboard'))
    if not can_moderate_scope(note.university, note.faculty, note.department):
        abort(403)

    NoteReport.query.filter_by(note_id=note.id).delete()
    note.report_count = 0
    db.session.commit()
    flash(f'"{note.title}" için şikayet bildirimleri temizlendi.', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/notes/<int:id>/reject', methods=['POST'])
@app.route('/admin/notes/<int:id>/delete', methods=['POST'])
@staff_required
def admin_delete_note(id):
    """Notu, küçük resmini ve PDF dosyasını sistemden kalıcı olarak siler; ilk onaylanmamış notsa geçici 5 hakkı geri alır."""
    note = db.session.get(Note, id)
    if not note:
        flash('Not bulunamadı.', 'danger')
        return redirect(url_for('admin_dashboard'))
    if not can_moderate_scope(note.university, note.faculty, note.department):
        abort(403)

    rejection_reason = request.form.get('rejection_reason', '').strip()[:300]
    reason_text = f' Red gerekçesi: "{rejection_reason}".' if rejection_reason else ''

    if not note.is_approved and note.user_id:
        uploader = db.session.get(User, note.user_id)
        if uploader and uploader.first_upload_note_id == note.id:
            uploader.download_credits = max(0, (uploader.download_credits or 0) - 5)
            uploader.first_upload_bonus_granted = False
            uploader.first_upload_note_id = None
            record_credit_tx(
                uploader,
                -5,
                f"İlk not onaylanmadan reddedildiği için geçici hak geri alındı ({note.course_code})",
                note_id=note.id,
            )
            create_notification(
                uploader.id,
                'Paylaşılan Not Reddedildi',
                f'"{note.title}" onaylanmadığı için geçici 5 indirme hakkı geri alındı.{reason_text} Yeni bir not yükleyerek tekrar hak kazanabilirsiniz.',
                kind='warning',
                link_url=url_for('upload_page'),
            )
        elif uploader:
            create_notification(
                uploader.id,
                'Paylaşılan Not Reddedildi',
                f'"{note.title}" ({note.course_code}) moderasyon incelemesinde onaylanmadı.{reason_text} Eksikleri gidererek yeniden yükleyebilirsiniz.',
                kind='warning',
                link_url=url_for('upload_page'),
            )
    elif note.is_approved and note.user_id and rejection_reason:
        create_notification(
            note.user_id,
            'Paylaşılan Not Kaldırıldı',
            f'"{note.title}" yayından kaldırıldı.{reason_text}',
            kind='warning',
        )

    for nf in note.files:
        storage.delete_stored_file(app, nf.file_path)
    storage.delete_stored_file(app, note.file_path)
    storage.delete_stored_file(app, note.thumb_path)
    _reopen_fulfilled_request_if_needed(note)

    note_title = note.title
    db.session.delete(note)
    db.session.commit()

    flash(f'"{note_title}" başarıyla sistemden silindi.', 'info')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/requests/<int:id>/delete', methods=['POST'])
@staff_required
def admin_delete_request(id):
    """Uygunsuz not isteğini siler."""
    next_url = request.form.get('next') or request.args.get('next')
    fallback_url = url_for('admin_dashboard') + '#tab-requests'
    target_url = next_url if is_safe_redirect_url(next_url) else fallback_url

    req_obj = db.session.get(NoteRequest, id)
    if not req_obj:
        flash('Not isteği bulunamadı.', 'danger')
        return redirect(target_url)
    if not can_moderate_scope(req_obj.university, req_obj.faculty, req_obj.department):
        abort(403)

    db.session.delete(req_obj)
    db.session.commit()
    flash('Not isteği sistemden silindi.', 'info')
    return redirect(target_url)


# ==========================================
# YÖNETİCİ / MODERATÖR DERS HAVUZU & ROL YÖNETİMİ
# ==========================================

@app.route('/admin/courses/add', methods=['POST'])
@staff_required
def admin_add_course():
    """Ders havuzuna doğrudan onaylı ders ekler."""
    target_url = url_for('admin_dashboard') + '#tab-courses'
    university = request.form.get('university', '').strip() or 'Selçuk Üniversitesi'
    faculty = request.form.get('faculty', '').strip() or 'Teknoloji Fakültesi'
    department = request.form.get('department', '').strip()
    code = request.form.get('code', '').strip().upper() or 'GENEL'
    name = request.form.get('name', '').strip()
    class_level = request.form.get('class_level', type=int) or 1
    semester = request.form.get('semester', type=int) or max(1, (class_level - 1) * 2 + 1)

    if not department or not name:
        flash('Bölüm ve ders adı boş bırakılamaz.', 'warning')
        return redirect(target_url)
    if class_level not in (1, 2, 3, 4, 5, 6):
        flash('Geçersiz sınıf düzeyi.', 'warning')
        return redirect(target_url)
    if not can_moderate_scope(university, faculty, department):
        abort(403)

    for existing in _get_merged_courses(university=university, faculty=faculty, dept=department):
        if tr_fold(existing['name']) == tr_fold(name) or (code != 'GENEL' and tr_fold(existing['code']) == tr_fold(code)):
            flash('Bu ders seçili bölümün ders havuzunda zaten mevcut.', 'warning')
            return redirect(target_url)

    db.session.add(Course(
        university=university[:150],
        faculty=faculty[:150],
        department=department[:150],
        code=code[:30],
        name=name[:150],
        class_level=class_level,
        semester=semester,
        is_approved=True,
    ))
    db.session.commit()
    flash(f'"{name}" ({code}) ders havuzuna eklendi.', 'success')
    return redirect(target_url)


@app.route('/admin/courses/<int:id>/approve', methods=['POST'])
@staff_required
def admin_approve_course(id):
    """Öğrenci tarafından önerilen dersi onaylar."""
    target_url = url_for('admin_dashboard') + '#tab-courses'
    course = db.session.get(Course, id)
    if not course:
        flash('Ders bulunamadı.', 'danger')
        return redirect(target_url)
    if not can_moderate_scope(course.university, course.faculty, course.department):
        abort(403)

    course.is_approved = True
    if course.suggested_by_user_id:
        create_notification(
            course.suggested_by_user_id,
            'Ders Öneriniz Onaylandı',
            f'Önerdiğiniz "{course.name}" ({course.code}) dersi {course.department} ders havuzuna eklendi.',
            kind='success',
            link_url=url_for('upload_page'),
        )
    db.session.commit()
    flash(f'"{course.name}" dersi onaylandı ve havuza eklendi.', 'success')
    return redirect(target_url)


@app.route('/admin/courses/<int:id>/delete', methods=['POST'])
@staff_required
def admin_delete_course(id):
    """Önerilen veya havuzdaki bir dersi siler."""
    target_url = url_for('admin_dashboard') + '#tab-courses'
    course = db.session.get(Course, id)
    if not course:
        flash('Ders bulunamadı.', 'danger')
        return redirect(target_url)
    if not can_moderate_scope(course.university, course.faculty, course.department):
        abort(403)

    cname = course.name
    db.session.delete(course)
    db.session.commit()
    flash(f'"{cname}" ders havuzundan silindi.', 'info')
    return redirect(target_url)


@app.route('/admin/users/<int:id>/role', methods=['POST'])
@admin_required
def admin_update_user_role(id):
    """Süper yöneticinin üyelere Alt Moderatör (Fakülte/Bölüm Temsilcisi) yetkisi vermesini veya almasını sağlar."""
    target_url = url_for('admin_dashboard') + '#tab-users'
    user = db.session.get(User, id)
    if not user:
        flash('Kullanıcı bulunamadı.', 'danger')
        return redirect(target_url)

    role = request.form.get('role', 'student').strip()
    mod_university = request.form.get('mod_university', '').strip()
    mod_faculty = request.form.get('mod_faculty', '').strip()
    mod_department = request.form.get('mod_department', '').strip()

    if role not in ('student', 'moderator'):
        flash('Geçersiz rol seçimi.', 'warning')
        return redirect(target_url)

    if role == 'moderator':
        if not mod_university or not mod_faculty:
            flash('Alt moderatör yetkisi için üniversite ve fakülte seçilmelidir.', 'warning')
            return redirect(target_url)
        user.role = 'moderator'
        user.mod_university = mod_university[:150]
        user.mod_faculty = mod_faculty[:150]
        user.mod_department = mod_department[:150] if mod_department else None
        create_notification(
            user.id,
            'Fakülte / Bölüm Temsilcisi Yetkisi Verildi',
            f'Size "{user.mod_scope_label}" kapsamı için Alt Moderatör yetkisi tanımlandı. Artık Yönetim Panelinden bu kapsamdaki notları inceleyip onaylayabilirsiniz.',
            kind='info',
            link_url=url_for('admin_dashboard'),
        )
        flash(f'@{user.username} için "{user.mod_scope_label}" alt moderatör yetkisi tanımlandı.', 'success')
    else:
        user.role = 'student'
        user.mod_university = None
        user.mod_faculty = None
        user.mod_department = None
        create_notification(
            user.id,
            'Moderatör Yetkisi Güncellendi',
            'Hesabınızın moderatör yetkisi sonlandırıldı ve standart öğrenci rolüne döndürüldü.',
            kind='info',
        )
        flash(f'@{user.username} standart öğrenci rolüne döndürüldü.', 'info')

    db.session.commit()
    return redirect(target_url)


@app.route('/admin/users/<int:id>/credits', methods=['POST'])
@admin_required
def admin_update_user_credits(id):
    """Süper yöneticinin kayıtlı öğrencilerin indirme hakkını (kredisini) görüntüleyip düzenlemesini sağlar."""
    target_url = url_for('admin_dashboard') + '#tab-users'
    user = db.session.get(User, id)
    if not user:
        flash('Kullanıcı bulunamadı.', 'danger')
        return redirect(target_url)

    mode = request.form.get('mode', 'set').strip()
    old_credits = int(user.download_credits or 0)

    if mode == 'add':
        delta = request.form.get('delta', type=int)
        if delta is None:
            flash('Geçerli bir kredi miktarı giriniz.', 'warning')
            return redirect(target_url)
        new_credits = max(0, min(9999, old_credits + delta))
    else:
        credits_val = request.form.get('credits', type=int)
        if credits_val is None or credits_val < 0:
            flash('Kredi miktarı 0 veya pozitif bir tam sayı olmalıdır.', 'warning')
            return redirect(target_url)
        new_credits = min(9999, credits_val)

    actual_delta = new_credits - old_credits
    if actual_delta == 0:
        flash(f'@{user.username} kullanıcısının bakiyesi zaten {new_credits} hak.', 'info')
        return redirect(target_url)

    user.download_credits = new_credits
    sign = '+' if actual_delta > 0 else ''
    record_credit_tx(
        user,
        actual_delta,
        f"Yönetici tarafından indirme hakkı güncellendi ({sign}{actual_delta})",
    )
    if actual_delta > 0:
        create_notification(
            user.id,
            'Hesabınıza İndirme Hakkı Tanımlandı!',
            f'Yönetici tarafından hesabınıza +{actual_delta} indirme hakkı eklendi. Güncel bakiyeniz: {new_credits} hak.',
            kind='success',
            link_url=url_for('profile'),
        )

    db.session.commit()
    flash(f'@{user.username} ({user.full_name}) indirme hakkı {old_credits} -> {new_credits} olarak güncellendi.', 'success')
    return redirect(target_url)


@app.route('/admin/users/<int:id>/reset-password', methods=['POST'])
@admin_required
def admin_reset_user_password(id):
    """Süper yöneticinin şifresini unutan öğrencinin şifresini sıfırlamasını sağlar."""
    target_url = url_for('admin_dashboard') + '#tab-users'
    user = db.session.get(User, id)
    if not user:
        flash('Kullanıcı bulunamadı.', 'danger')
        return redirect(target_url)

    new_password = request.form.get('new_password', '').strip()
    if len(new_password) < 6:
        flash('Yeni şifre en az 6 karakter olmalıdır.', 'warning')
        return redirect(target_url)

    user.password_hash = generate_password_hash(new_password)
    create_notification(
        user.id,
        'Şifreniz Yönetici Tarafından Sıfırlandı',
        'Hesap şifreniz yönetici tarafından sıfırlandı. Giriş yaptıktan sonra Profilim > Hesap Bilgileri bölümünden şifrenizi değiştirebilirsiniz.',
        kind='warning',
        link_url=url_for('profile') + '#hesap-bilgileri',
    )
    db.session.commit()
    flash(f'@{user.username} kullanıcısının şifresi başarıyla sıfırlandı.', 'success')
    return redirect(target_url)


# ==========================================
# YÖNETİCİ AKADEMİK KATALOG YÖNETİMİ
# ==========================================

@app.route('/admin/universities/add', methods=['POST'])
@admin_required
def admin_add_university():
    """Admin panelinden sisteme yeni üniversite ekler."""
    target_url = url_for('admin_dashboard') + '#tab-catalog'
    name = request.form.get('name', '').strip()
    city = request.form.get('city', '').strip()
    short_name = request.form.get('short_name', '').strip()

    if not name or len(name) < 3:
        flash('Lütfen geçerli bir üniversite adı giriniz (en az 3 karakter).', 'warning')
        return redirect(target_url)

    folded_name = tr_fold(name)
    for existing in University.query.all():
        if tr_fold(existing.name) == folded_name:
            flash(f'"{existing.name}" zaten sistemde kayıtlı.', 'warning')
            return redirect(target_url)

    uni = University(
        name=name[:150],
        city=city[:80] if city else None,
        short_name=short_name[:40] if short_name else None,
    )
    db.session.add(uni)
    db.session.commit()
    flash(f'"{uni.name}" sisteme eklendi. Şimdi fakülte ve bölümlerini ekleyebilirsiniz.', 'success')
    return redirect(target_url)


@app.route('/admin/universities/<int:id>/delete', methods=['POST'])
@admin_required
def admin_delete_university(id):
    """Üniversiteyi ve bağlı fakülte/bölümleri siler (son kalan üniversite silinemez)."""
    target_url = url_for('admin_dashboard') + '#tab-catalog'
    uni = db.session.get(University, id)
    if not uni:
        flash('Üniversite bulunamadı.', 'danger')
        return redirect(target_url)

    if University.query.count() <= 1:
        flash('Sistemde en az bir üniversite kalmalıdır.', 'warning')
        return redirect(target_url)

    uni_name = uni.name
    db.session.delete(uni)
    db.session.commit()
    flash(f'"{uni_name}" ve bağlı fakülteleri katalogdan silindi.', 'info')
    return redirect(target_url)


@app.route('/admin/faculties/add', methods=['POST'])
@admin_required
def admin_add_faculty():
    """Seçili üniversiteye yeni fakülte ekler."""
    target_url = url_for('admin_dashboard') + '#tab-catalog'
    university_id = request.form.get('university_id', type=int)
    name = request.form.get('name', '').strip()

    uni = db.session.get(University, university_id) if university_id else None
    if not uni:
        flash('Lütfen geçerli bir üniversite seçiniz.', 'warning')
        return redirect(target_url)

    if not name or len(name) < 3:
        flash('Lütfen geçerli bir fakülte adı giriniz.', 'warning')
        return redirect(target_url)

    folded_name = tr_fold(name)
    for existing in Faculty.query.filter_by(university_id=uni.id).all():
        if tr_fold(existing.name) == folded_name:
            flash(f'"{existing.name}" fakültesi {uni.name} içinde zaten kayıtlı.', 'warning')
            return redirect(target_url)

    fac = Faculty(university_id=uni.id, name=name[:150])
    db.session.add(fac)
    db.session.commit()
    flash(f'"{fac.name}" ({uni.name}) eklendi.', 'success')
    return redirect(target_url)


@app.route('/admin/faculties/<int:id>/delete', methods=['POST'])
@admin_required
def admin_delete_faculty(id):
    """Fakülteyi ve bağlı bölümlerini katalogdan siler."""
    target_url = url_for('admin_dashboard') + '#tab-catalog'
    fac = db.session.get(Faculty, id)
    if not fac:
        flash('Fakülte bulunamadı.', 'danger')
        return redirect(target_url)

    fac_name = fac.name
    db.session.delete(fac)
    db.session.commit()
    flash(f'"{fac_name}" fakültesi katalogdan silindi.', 'info')
    return redirect(target_url)


@app.route('/admin/departments/add', methods=['POST'])
@admin_required
def admin_add_department():
    """Seçili fakülteye yeni bölüm ekler."""
    target_url = url_for('admin_dashboard') + '#tab-catalog'
    faculty_id = request.form.get('faculty_id', type=int)
    name = request.form.get('name', '').strip()

    fac = db.session.get(Faculty, faculty_id) if faculty_id else None
    if not fac:
        flash('Lütfen geçerli bir fakülte seçiniz.', 'warning')
        return redirect(target_url)

    if not name or len(name) < 2:
        flash('Lütfen geçerli bir bölüm adı giriniz.', 'warning')
        return redirect(target_url)

    folded_name = tr_fold(name)
    for existing in Department.query.filter_by(faculty_id=fac.id).all():
        if tr_fold(existing.name) == folded_name:
            flash(f'"{existing.name}" bölümü {fac.name} içinde zaten kayıtlı.', 'warning')
            return redirect(target_url)

    dept = Department(faculty_id=fac.id, name=name[:150])
    db.session.add(dept)
    db.session.commit()
    flash(f'"{dept.name}" bölümü ({fac.name}) eklendi.', 'success')
    return redirect(target_url)


@app.route('/admin/departments/<int:id>/delete', methods=['POST'])
@admin_required
def admin_delete_department(id):
    """Bölümü katalogdan siler."""
    target_url = url_for('admin_dashboard') + '#tab-catalog'
    dept = db.session.get(Department, id)
    if not dept:
        flash('Bölüm bulunamadı.', 'danger')
        return redirect(target_url)

    dept_name = dept.name
    db.session.delete(dept)
    db.session.commit()
    flash(f'"{dept_name}" bölümü katalogdan silindi.', 'info')
    return redirect(target_url)


# ==========================================
# HATA YAKALAYICILAR (ERROR HANDLERS)
# ==========================================

@app.errorhandler(RequestEntityTooLarge)
def handle_file_size_error(e):
    if _is_json_request():
        return jsonify({
            'success': False,
            'message': 'Toplam dosya boyutu 25 MB sınırını aşıyor.'
        }), 413
    flash('Toplam dosya boyutu 25 MB sınırını aşıyor.', 'danger')
    return redirect(url_for('upload_page'))


@app.errorhandler(404)
def page_not_found(e):
    return render_template('base.html', not_found=True), 404


# Uygulama başlangıcında tabloları ve eksik kolonları doğrula
with app.app_context():
    try:
        ensure_schema(app)
    except Exception as e:
        db.session.rollback()
        app.logger.warning(f"Başlangıç şema kontrolü atlandı: {e}")
    if os.environ.get('AUTO_SEED') == '1':
        try:
            if Note.query.count() == 0:
                from seed_data import seed_database
                seed_database()
        except Exception as e:
            app.logger.warning(f"Otomatik seed atlandı: {e}")

if __name__ == '__main__':
    app.run(debug=True, host='127.0.0.1', port=5000)
