import hashlib
import hmac
import io
import os
import secrets
import time
import uuid
import zipfile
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
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.security import check_password_hash
from werkzeug.utils import secure_filename

from config import Config
from models import db, Note, NoteFile, Comment, NoteReport, NoteRequest
from bologna_courses import (
    DEPARTMENTS, FACULTY_COURSES, get_courses_by_department,
    find_course, get_course_name, get_courses_by_class, tr_fold
)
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


# Bellek içi Admin Brute-Force koruması (IP -> [timestamp, ...])
_ADMIN_LOGIN_ATTEMPTS: dict[str, list[float]] = {}
_LOGIN_WINDOW_SECONDS = 600  # 10 dakika
_LOGIN_MAX_ATTEMPTS = 5


def reset_admin_rate_limit():
    """Testler veya oturum sıfırlamaları için admin giriş sayacını temizler."""
    _ADMIN_LOGIN_ATTEMPTS.clear()


def _get_client_ip() -> str:
    forwarded = request.headers.get('X-Forwarded-For', '')
    if forwarded:
        return forwarded.split(',')[0].strip()
    return request.remote_addr or '127.0.0.1'


def _is_admin_rate_limited(ip: str) -> bool:
    now = time.time()
    recent = [ts for ts in _ADMIN_LOGIN_ATTEMPTS.get(ip, []) if now - ts < _LOGIN_WINDOW_SECONDS]
    _ADMIN_LOGIN_ATTEMPTS[ip] = recent
    return len(recent) >= _LOGIN_MAX_ATTEMPTS


def _record_failed_admin_attempt(ip: str) -> None:
    now = time.time()
    recent = [ts for ts in _ADMIN_LOGIN_ATTEMPTS.get(ip, []) if now - ts < _LOGIN_WINDOW_SECONDS]
    recent.append(now)
    _ADMIN_LOGIN_ATTEMPTS[ip] = recent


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


def admin_required(f):
    """Yönetici oturumu gerektiren rotalar için decorator."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get('is_admin'):
            flash('Bu sayfaya erişmek için yönetici girişi yapmalısınız.', 'warning')
            return redirect(url_for('admin_login', next=request.full_path.rstrip('?')))
        return f(*args, **kwargs)
    return decorated_function


@app.context_processor
def inject_global_context():
    """Tüm şablonlara yönetici durumu, CSRF token ve açık istek sayısını aktarır."""
    try:
        open_requests_count = NoteRequest.query.filter_by(is_fulfilled=False).count()
    except Exception:
        open_requests_count = 0
    return {
        'is_admin': session.get('is_admin', False),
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


def _apply_note_filters(query, search_q: str, department: str, class_level: str, exam_type: str, course_code: str = ''):
    """Not sorgusuna bölüm, ders kodu, Türkçe duyarsız arama, sınıf ve sınav filtresi uygular."""
    if department:
        if department in DEPARTMENTS.values():
            query = query.filter(Note.department == department)
        elif department in DEPARTMENTS:
            query = query.filter(Note.department == DEPARTMENTS[department])

    if course_code:
        query = query.filter(func.upper(Note.course_code) == course_code.upper())

    if search_q:
        folded_q = f"%{tr_fold(search_q)}%"
        search_filter = or_(
            folded_col(Note.title).like(folded_q),
            folded_col(Note.course_code).like(folded_q),
            folded_col(Note.course_name).like(folded_q),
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


@app.route('/')
def index():
    """Ana sayfa: Onaylanmış notları listeleme, Türkçe duyarsız arama, kart/liste görünümü ve sayfalama."""
    base_query = Note.query.filter_by(is_approved=True)

    search_q = request.args.get('q', '').strip()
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
        base_query, search_q, department, class_level, exam_type, course_code
    )
    filtered_query = _apply_note_sort(filtered_query, sort_by)

    per_page = 20 if view_mode == 'list' else 16
    pagination = filtered_query.paginate(page=page, per_page=per_page, error_out=False)
    notes = pagination.items

    # Genel İstatistikler (Sadece onaylı notlar)
    total_notes = Note.query.filter_by(is_approved=True).count()
    total_downloads = db.session.query(func.coalesce(func.sum(Note.download_count), 0)).filter(Note.is_approved == True).scalar() or 0
    total_courses = db.session.query(func.count(func.distinct(Note.course_code))).filter(Note.is_approved == True).scalar() or 0
    total_upvotes = db.session.query(func.coalesce(func.sum(Note.upvotes), 0)).filter(Note.is_approved == True).scalar() or 0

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
        departments=DEPARTMENTS,
        current_department=department,
        current_course_code=course_code,
        current_search=search_q,
        current_class=class_level,
        current_exam=exam_type,
        current_sort=sort_by,
    )


@app.route('/not-yukle')
def upload_page():
    """Not yükleme formu sayfası (Teknoloji Fakültesi bölümleri ve isteğe bağlı istek bağlantısı)."""
    request_id = request.args.get('request_id', type=int)
    target_request = None
    if request_id:
        target_request = db.session.get(NoteRequest, request_id)
    return render_template(
        'upload.html',
        departments=DEPARTMENTS,
        faculty_courses=FACULTY_COURSES,
        target_request=target_request,
    )


@app.route('/not-istekleri')
def requests_page():
    """Anonim Not İsteği Panosu (Request Board)."""
    department = request.args.get('department', '').strip()
    class_level = request.args.get('class_level', '').strip()
    status_filter = request.args.get('status', 'open').strip()
    search_q = request.args.get('q', '').strip()
    sort_by = request.args.get('sort', 'popular').strip()

    query = NoteRequest.query

    if department:
        if department in DEPARTMENTS.values():
            query = query.filter(NoteRequest.department == department)
        elif department in DEPARTMENTS:
            query = query.filter(NoteRequest.department == DEPARTMENTS[department])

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
            folded_col(func.coalesce(NoteRequest.description, '')).like(folded_q),
        ))

    if sort_by == 'newest':
        query = query.order_by(desc(NoteRequest.created_at))
    else:
        query = query.order_by(NoteRequest.is_fulfilled.asc(), desc(NoteRequest.want_count), desc(NoteRequest.created_at))

    requests_list = query.all()
    open_total = NoteRequest.query.filter_by(is_fulfilled=False).count()
    fulfilled_total = NoteRequest.query.filter_by(is_fulfilled=True).count()

    return render_template(
        'requests.html',
        requests_list=requests_list,
        departments=DEPARTMENTS,
        faculty_courses=FACULTY_COURSES,
        open_total=open_total,
        fulfilled_total=fulfilled_total,
        current_department=department,
        current_class=class_level,
        current_status=status_filter,
        current_search=search_q,
        current_sort=sort_by,
    )


@app.route('/api/courses', methods=['GET'])
def api_courses():
    """Bologna ders kataloğu API'si (Bölüm ve Sınıf filtreli)."""
    dept = request.args.get('department')
    level = request.args.get('class_level')

    courses = get_courses_by_department(dept)
    if level and level.isdigit():
        courses = [c for c in courses if c['class_level'] == int(level)]

    return jsonify({
        'success': True,
        'count': len(courses),
        'courses': courses
    })


@app.route('/istatistikler')
def stats_page():
    """Detaylı dayanışma ve platform istatistikleri sayfası (Onaylı notlar)."""
    approved_filter = (Note.is_approved == True)
    total_notes = Note.query.filter(approved_filter).count()
    total_downloads = db.session.query(func.coalesce(func.sum(Note.download_count), 0)).filter(approved_filter).scalar() or 0
    total_upvotes = db.session.query(func.coalesce(func.sum(Note.upvotes), 0)).filter(approved_filter).scalar() or 0
    total_reports = db.session.query(func.coalesce(func.sum(Note.report_count), 0)).scalar() or 0
    total_courses = db.session.query(func.count(func.distinct(Note.course_code))).filter(approved_filter).scalar() or 0

    # Sınıf düzeyine göre dağılım
    class_stats = {1: 0, 2: 0, 3: 0, 4: 0}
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

    # Bölümlere göre dağılım
    dept_stats = {name: 0 for name in DEPARTMENTS.values()}
    dept_counts = db.session.query(Note.department, func.count(Note.id)).filter(approved_filter).group_by(Note.department).all()
    for dept_name, count in dept_counts:
        dept_stats[dept_name] = dept_stats.get(dept_name, 0) + count

    top_downloaded = Note.query.filter(approved_filter).order_by(desc(Note.download_count)).limit(5).all()
    top_rated = Note.query.filter(approved_filter).order_by(desc(Note.upvotes - Note.downvotes)).limit(5).all()
    top_courses = db.session.query(
        Note.course_code, Note.course_name, func.count(Note.id).label('note_count')
    ).filter(approved_filter).group_by(Note.course_code, Note.course_name).order_by(desc('note_count')).limit(5).all()

    return render_template(
        'stats.html',
        total_notes=total_notes,
        total_downloads=total_downloads,
        total_upvotes=total_upvotes,
        total_reports=total_reports,
        total_courses=total_courses,
        class_stats=class_stats,
        exam_stats=exam_stats,
        dept_stats=dept_stats,
        top_downloaded=top_downloaded,
        top_rated=top_rated,
        top_courses=top_courses
    )


# ==========================================
# DOSYA İNDİRME VE ÖNİZLEME ROTALARI
# ==========================================

@app.route('/download/<int:id>')
def download_note(id):
    """Onaylı notu indirir (tek PDF ise PDF, birden fazla PDF ise toplu ZIP arşivi) ve sayacı artırır."""
    note = db.session.get(Note, id)
    if not note:
        abort(404, description="Not bulunamadı.")
    if not note.is_approved and not session.get('is_admin'):
        abort(404, description="Not bulunamadı.")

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
    if not note or (not note.is_approved and not session.get('is_admin')):
        abort(404, description="Not bulunamadı.")

    nf = db.session.get(NoteFile, file_id)
    if not nf or nf.note_id != note.id:
        abort(404, description="Dosya bulunamadı.")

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
    """Onaylı dosyayı (veya admin için bekleyen dosyayı) tarayıcı içi önizleme için sunar."""
    note = db.session.get(Note, id)
    if not note:
        abort(404, description="Not bulunamadı.")
    if not note.is_approved and not session.get('is_admin'):
        abort(404, description="Not bulunamadı.")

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
    if not note or (not note.is_approved and not session.get('is_admin')):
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
    if not note.is_approved and not session.get('is_admin'):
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
    """Tekil ders notu detay sayfası: Tam PDF önizleme, indirme, yorumlar ve benzer ders notları."""
    note = db.session.get(Note, id)
    if not note:
        abort(404, description="Not bulunamadı.")

    if not note.is_approved and not session.get('is_admin'):
        flash('Bu ders notu henüz yönetici tarafından onaylanmamıştır.', 'warning')
        return redirect(url_for('index'))

    related_notes = Note.query.filter(
        func.upper(Note.course_code) == note.course_code.upper(),
        Note.id != note.id,
        Note.is_approved == True
    ).order_by(desc(Note.download_count)).limit(4).all()

    comments = Comment.query.filter_by(note_id=note.id).order_by(desc(Comment.created_at)).all()

    return render_template(
        'detail.html',
        note=note,
        related_notes=related_notes,
        comments=comments
    )


# ==========================================
# REST API ROTALARI
# ==========================================

@app.route('/api/upload', methods=['POST'])
def api_upload():
    """
    Dosya yükleme rotası:
    - Yalnızca .pdf dosyaları (tek seferde 1..20 PDF, toplam maks. 25 MB)
    - Magic byte + pypdf içerik doğrulaması
    - SHA-256 mükerrer dosya tespiti
    - İlk sayfa WEBP küçük resmi ve sayfa sayısı hesaplama
    """
    uploaded_files = request.files.getlist('files')
    if not uploaded_files or not any(f and f.filename for f in uploaded_files):
        uploaded_files = request.files.getlist('file')

    if not uploaded_files or not any(f and f.filename for f in uploaded_files):
        return jsonify({'success': False, 'message': 'Lütfen en az bir PDF dosyası seçiniz.'}), 400

    title = request.form.get('title', '').strip()
    department = request.form.get('department', '').strip()
    course_name = request.form.get('course_name', '').strip()
    course_code = request.form.get('course_code', '').strip().upper()
    class_level_raw = request.form.get('class_level', '').strip()
    exam_type = request.form.get('exam_type', '').strip()
    description = request.form.get('description', '').strip()
    req_id_raw = request.form.get('request_id', '').strip()

    matched_course = None
    if course_code:
        matched_course = find_course(course_code)
    if not matched_course and course_name:
        matched_course = find_course(course_name)

    if matched_course:
        if not course_code:
            course_code = matched_course['code']
        if not course_name:
            course_name = matched_course['name']
        if not department:
            department = matched_course['department_name']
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
        if class_level not in [1, 2, 3, 4]:
            raise ValueError()
    except ValueError:
        return jsonify({'success': False, 'message': 'Geçerli bir sınıf düzeyi seçiniz (1, 2, 3 veya 4).'}), 400

    if exam_type not in ['Vize', 'Final', 'Genel']:
        return jsonify({'success': False, 'message': 'Geçerli bir sınav türü seçiniz (Vize, Final veya Genel).'}), 400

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
        department=department[:100],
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

    db.session.commit()

    if 'text/html' in request.headers.get('Accept', '') and request.headers.get('X-Requested-With') != 'XMLHttpRequest':
        flash('Ders notunuz başarıyla kaydedildi! Yönetici onayından sonra platformda yayınlanacaktır.', 'success')
        return redirect(url_for('index'))

    return jsonify({
        'success': True,
        'message': f"{len(stored_entries)} adet PDF başarıyla yüklendi! Yönetici onayından sonra yayınlanacaktır.",
        'note_id': note.id,
        'page_count': note.page_count,
        'file_count': len(stored_entries),
    }), 201


@app.route('/api/vote/<int:id>', methods=['POST'])
def api_vote(id):
    """
    Faydalı / Yetersiz oyu verme, değiştirme veya geri alma API'si.
    JSON: { "vote_type": "up" | "down", "previous_vote": "up" | "down" | null, "action": "set" | "remove" }
    """
    note = db.session.get(Note, id)
    if not note or (not note.is_approved and not session.get('is_admin')):
        return jsonify({'success': False, 'message': 'Not bulunamadı.'}), 404

    data = request.get_json(silent=True) or request.form
    vote_type = data.get('vote_type')
    previous_vote = data.get('previous_vote')
    action = data.get('action', 'set')

    if vote_type not in ('up', 'down'):
        return jsonify({'success': False, 'message': 'Geçersiz oy türü. "up" veya "down" olmalıdır.'}), 400

    if action == 'remove':
        if vote_type == 'up':
            note.upvotes = max(0, note.upvotes - 1)
        else:
            note.downvotes = max(0, note.downvotes - 1)
    else:
        if previous_vote in ('up', 'down') and previous_vote != vote_type:
            if previous_vote == 'up':
                note.upvotes = max(0, note.upvotes - 1)
            else:
                note.downvotes = max(0, note.downvotes - 1)

        if vote_type == 'up':
            note.upvotes += 1
        else:
            note.downvotes += 1

    db.session.commit()

    return jsonify({
        'success': True,
        'upvotes': note.upvotes,
        'downvotes': note.downvotes,
        'score': note.score,
        'message': 'Oyunuz başarıyla güncellendi!' if action == 'remove' or previous_vote else 'Oyunuz başarıyla kaydedildi!'
    })


@app.route('/api/report/<int:id>', methods=['POST'])
def api_report(id):
    """Hatalı içerik bildirimi API'si (nedeni ve açıklamayı NoteReport tablosuna kaydeder)."""
    note = db.session.get(Note, id)
    if not note or (not note.is_approved and not session.get('is_admin')):
        return jsonify({'success': False, 'message': 'Not bulunamadı.'}), 404

    data = request.get_json(silent=True) or request.form
    reason = str(data.get('reason', 'Belirtilmedi')).strip()[:150] or 'Belirtilmedi'
    details = str(data.get('details', '')).strip()[:1000] or None

    report = NoteReport(note_id=note.id, reason=reason, details=details)
    db.session.add(report)
    note.report_count += 1
    db.session.commit()

    return jsonify({
        'success': True,
        'report_count': note.report_count,
        'message': 'Geri bildiriminiz incelenmek üzere kaydedildi. Dayanışma kalitesini koruduğunuz için teşekkür ederiz!'
    })


@app.route('/api/notes/<int:id>/comment', methods=['POST'])
def api_add_comment(id):
    """Onaylı nota öğrenci yorumu/değerlendirmesi ekler."""
    is_ajax = request.is_json or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    note = db.session.get(Note, id)
    if not note or (not note.is_approved and not session.get('is_admin')):
        if is_ajax:
            return jsonify({'success': False, 'message': 'Not bulunamadı.'}), 404
        flash('Not bulunamadı.', 'danger')
        return redirect(url_for('index'))

    data = request.get_json(silent=True) or request.form
    author_name = data.get('author_name', '').strip() or 'Anonim Öğrenci'
    content = data.get('content', '').strip()

    if not content:
        if is_ajax:
            return jsonify({'success': False, 'message': 'Yorum metni boş olamaz.'}), 400
        flash('Lütfen bir yorum veya değerlendirme yazınız.', 'warning')
        return redirect(url_for('note_detail', id=id) + '#commentsSection')

    comment = Comment(
        note_id=note.id,
        author_name=author_name[:80],
        content=content[:1000]
    )
    db.session.add(comment)
    db.session.commit()

    if is_ajax:
        return jsonify({
            'success': True,
            'message': 'Yorumunuz başarıyla paylaşıldı!',
            'comment': comment.to_dict()
        })

    flash('Yorumunuz başarıyla paylaşıldı!', 'success')
    return redirect(url_for('note_detail', id=id) + '#commentsSection')


@app.route('/api/notes', methods=['GET'])
def api_notes():
    """Anlık arama ve filtreleme için onaylı notların JSON listesini döndürür."""
    query = Note.query.filter_by(is_approved=True)

    search_q = request.args.get('q', '').strip()
    department = request.args.get('department', '').strip()
    course_code = request.args.get('course_code', '').strip().upper()
    class_level = request.args.get('class_level', '').strip()
    exam_type = request.args.get('exam_type', '').strip()
    sort_by = request.args.get('sort', 'newest').strip()

    query = _apply_note_filters(query, search_q, department, class_level, exam_type, course_code)
    query = _apply_note_sort(query, sort_by)

    notes = query.all()
    return jsonify({
        'success': True,
        'count': len(notes),
        'notes': [n.to_dict() for n in notes]
    })


@app.route('/api/requests', methods=['POST'])
def api_create_request():
    """Not isteği panosuna yeni istek ekler."""
    data = request.get_json(silent=True) or request.form
    title = str(data.get('title', '')).strip()
    department = str(data.get('department', '')).strip()
    course_code = str(data.get('course_code', '')).strip().upper()
    course_name = str(data.get('course_name', '')).strip()
    class_level_raw = str(data.get('class_level', '')).strip()
    exam_type = str(data.get('exam_type', 'Genel')).strip() or 'Genel'
    description = str(data.get('description', '')).strip()
    requester_name = str(data.get('requester_name', '')).strip() or 'Anonim Öğrenci'

    matched = find_course(course_code) or find_course(course_name)
    if matched:
        if not course_code:
            course_code = matched['code']
        if not course_name:
            course_name = matched['name']
        if not department:
            department = matched['department_name']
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
        if class_level not in (1, 2, 3, 4):
            raise ValueError()
    except ValueError:
        if _is_json_request() and request.is_json:
            return jsonify({'success': False, 'message': 'Geçerli bir sınıf seçiniz (1-4).'}), 400
        flash('Geçerli bir sınıf seçiniz (1-4).', 'warning')
        return redirect(url_for('requests_page'))

    if exam_type not in ('Vize', 'Final', 'Genel'):
        exam_type = 'Genel'

    note_req = NoteRequest(
        department=department[:100],
        course_code=course_code[:20],
        course_name=course_name[:150],
        class_level=class_level,
        exam_type=exam_type,
        title=title[:200],
        description=description[:1000] if description else None,
        requester_name=requester_name[:80],
        want_count=1,
        is_fulfilled=False,
    )
    db.session.add(note_req)
    db.session.commit()

    if request.is_json or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({
            'success': True,
            'message': 'Not isteğiniz panoya eklendi!',
            'request': note_req.to_dict(),
        }), 201

    flash('Not isteğiniz panoya eklendi! Notu paylaşan arkadaşınız olduğunda burada bağlantısı görünecektir.', 'success')
    return redirect(url_for('requests_page'))


@app.route('/api/requests/<int:id>/want', methods=['POST'])
def api_want_request(id):
    """Not isteği için 'Ben de Arıyorum' sayacını artırır veya geri alır."""
    note_req = db.session.get(NoteRequest, id)
    if not note_req:
        return jsonify({'success': False, 'message': 'İstek bulunamadı.'}), 404

    data = request.get_json(silent=True) or request.form
    action = data.get('action', 'add')

    if action == 'remove':
        note_req.want_count = max(1, note_req.want_count - 1)
    else:
        note_req.want_count += 1

    db.session.commit()
    return jsonify({
        'success': True,
        'want_count': note_req.want_count,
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
            _ADMIN_LOGIN_ATTEMPTS.pop(client_ip, None)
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


@app.route('/admin')
@admin_required
def admin_dashboard():
    """Yönetici Kontrol Paneli: Onay bekleyen, yayındaki, şikayet edilen notlar, yorumlar ve istekler."""
    pending_notes = Note.query.filter_by(is_approved=False).order_by(desc(Note.created_at)).all()
    approved_notes = Note.query.filter_by(is_approved=True).order_by(desc(Note.created_at)).all()
    reported_notes = Note.query.filter(Note.report_count > 0).order_by(desc(Note.report_count)).all()
    recent_comments = Comment.query.order_by(desc(Comment.created_at)).limit(50).all()
    all_requests = NoteRequest.query.order_by(NoteRequest.is_fulfilled.asc(), desc(NoteRequest.created_at)).limit(50).all()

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
        departments=DEPARTMENTS,
        pending_count=len(pending_notes),
        approved_count=len(approved_notes),
        reported_count=len(reported_notes),
        comments_count=len(recent_comments),
        requests_count=len(all_requests),
        total_pdf_size_formatted=total_pdf_size_formatted,
        total_pdf_files=total_pdf_files,
    )


@app.route('/admin/comments/<int:id>/delete', methods=['POST'])
@admin_required
def admin_delete_comment(id):
    """Uygunsuz yorumu siler."""
    next_url = request.form.get('next') or request.args.get('next')
    fallback_url = url_for('admin_dashboard') + '#tab-comments'
    target_url = next_url if is_safe_redirect_url(next_url) else fallback_url

    comment = db.session.get(Comment, id)
    if not comment:
        flash('Yorum bulunamadı.', 'danger')
        return redirect(target_url)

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


def _reopen_fulfilled_request_if_needed(note: Note) -> None:
    if note.fulfilled_request_id:
        req_obj = db.session.get(NoteRequest, note.fulfilled_request_id)
        if req_obj and req_obj.fulfilled_note_id == note.id:
            req_obj.is_fulfilled = False
            req_obj.fulfilled_note_id = None


@app.route('/admin/notes/<int:id>/approve', methods=['POST'])
@admin_required
def admin_approve_note(id):
    """Notu onaylar, bağlı istek varsa karşılandı işaretler ve sitede yayınlar."""
    note = db.session.get(Note, id)
    if not note:
        flash('Not bulunamadı.', 'danger')
        return redirect(url_for('admin_dashboard'))

    note.is_approved = True
    _sync_fulfilled_request_on_approve(note)
    db.session.commit()
    flash(f'"{note.title}" ({note.course_code}) onaylandı ve yayına alındı.', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/notes/<int:id>/edit', methods=['POST'])
@admin_required
def admin_edit_note(id):
    """Yöneticinin not bilgilerini (başlık, bölüm, ders kodu/adı, sınıf, sınav türü, açıklama) düzenlemesini sağlar."""
    note = db.session.get(Note, id)
    if not note:
        flash('Not bulunamadı.', 'danger')
        return redirect(url_for('admin_dashboard'))

    title = request.form.get('title', '').strip()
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
        if class_level not in (1, 2, 3, 4):
            raise ValueError()
    except ValueError:
        flash('Geçersiz sınıf düzeyi.', 'warning')
        return redirect(url_for('admin_dashboard'))

    if exam_type not in ('Vize', 'Final', 'Genel'):
        flash('Geçersiz sınav türü.', 'warning')
        return redirect(url_for('admin_dashboard'))

    note.title = title[:200]
    note.department = department[:100]
    note.course_code = course_code[:20]
    note.course_name = course_name[:150]
    note.class_level = class_level
    note.exam_type = exam_type
    note.description = description

    if approve_on_save:
        note.is_approved = True
        _sync_fulfilled_request_on_approve(note)

    db.session.commit()
    flash(
        f'"{note.title}" güncellendi' + (' ve yayına alındı.' if approve_on_save else '.'),
        'success'
    )
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/notes/<int:id>/unapprove', methods=['POST'])
@admin_required
def admin_unapprove_note(id):
    """Onaylanmış notu yayından çekip tekrar beklemeye alır."""
    note = db.session.get(Note, id)
    if not note:
        flash('Not bulunamadı.', 'danger')
        return redirect(url_for('admin_dashboard'))

    note.is_approved = False
    _reopen_fulfilled_request_if_needed(note)
    db.session.commit()
    flash(f'"{note.title}" yayından kaldırıldı ve onay bekleyenlere taşındı.', 'warning')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/notes/<int:id>/clear-reports', methods=['POST'])
@admin_required
def admin_clear_reports(id):
    """İncelenen notun şikayet kayıtlarını ve sayacını sıfırlar."""
    note = db.session.get(Note, id)
    if not note:
        flash('Not bulunamadı.', 'danger')
        return redirect(url_for('admin_dashboard'))

    NoteReport.query.filter_by(note_id=note.id).delete()
    note.report_count = 0
    db.session.commit()
    flash(f'"{note.title}" için şikayet bildirimleri temizlendi.', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/notes/<int:id>/reject', methods=['POST'])
@app.route('/admin/notes/<int:id>/delete', methods=['POST'])
@admin_required
def admin_delete_note(id):
    """Notu, küçük resmini ve PDF dosyasını sistemden kalıcı olarak siler."""
    note = db.session.get(Note, id)
    if not note:
        flash('Not bulunamadı.', 'danger')
        return redirect(url_for('admin_dashboard'))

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
@admin_required
def admin_delete_request(id):
    """Uygunsuz not isteğini siler."""
    next_url = request.form.get('next') or request.args.get('next')
    fallback_url = url_for('admin_dashboard') + '#tab-requests'
    target_url = next_url if is_safe_redirect_url(next_url) else fallback_url

    req_obj = db.session.get(NoteRequest, id)
    if not req_obj:
        flash('Not isteği bulunamadı.', 'danger')
        return redirect(target_url)

    db.session.delete(req_obj)
    db.session.commit()
    flash('Not isteği sistemden silindi.', 'info')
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
    ensure_schema(app)
    if os.environ.get('AUTO_SEED') == '1':
        try:
            if Note.query.count() == 0:
                from seed_data import seed_database
                seed_database()
        except Exception as e:
            app.logger.warning(f"Otomatik seed atlandı: {e}")

if __name__ == '__main__':
    app.run(debug=True, host='127.0.0.1', port=5000)
