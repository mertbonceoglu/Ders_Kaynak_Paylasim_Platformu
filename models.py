from datetime import date, datetime, timezone
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


def get_utc_now():
    return datetime.now(timezone.utc)


SECURITY_QUESTIONS: dict[str, str] = {
    'first_teacher': 'İlkokul öğretmeninizin adı nedir?',
    'first_pet': 'İlk evcil hayvanınızın adı nedir?',
    'mother_birth_city': 'Annenizin doğduğu şehir neresidir?',
    'childhood_friend': 'Çocukluk dönemindeki en yakın arkadaşınızın adı nedir?',
    'childhood_street': 'Çocukluğunuzun geçtiği mahalle veya sokağın adı nedir?',
    'favorite_book_movie': 'Unutamadığınız ilk kitap veya filmin adı nedir?',
    'highschool_teacher': 'Lisede en sevdiğiniz öğretmeninizin adı veya branşı nedir?',
    'dream_job': 'Çocukken hayalini kurduğunuz meslek neydi?',
}


def format_turkish_datetime(dt, include_time: bool = False, month_year_only: bool = False) -> str:
    if not dt:
        return ""
    months = [
        "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
        "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"
    ]
    month_name = months[dt.month - 1]
    if month_year_only:
        return f"{month_name} {dt.year}"
    base = f"{dt.day} {month_name} {dt.year}"
    if include_time:
        return f"{base} {dt.strftime('%H:%M')}"
    return base


def format_byte_size(num_bytes: int | None) -> str:
    """İnsan tarafından okunabilir dosya boyutu (B / KB / MB / GB)."""
    if not num_bytes or num_bytes == 0:
        return "Bilinmiyor"
    size = float(num_bytes)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if size < 1024.0:
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} TB"


_LEVEL_BADGE_CLASSES = {
    1: "badge-lvl-1",
    2: "badge-lvl-2",
    3: "badge-lvl-3",
    4: "badge-lvl-4",
    5: "badge-lvl-5",
    6: "badge-lvl-6",
}

_EXAM_BADGE_CLASSES = {
    "Vize": "badge-exam-vize",
    "Final": "badge-exam-final",
    "Genel": "badge-exam-genel",
}


def level_badge_class(class_level: int | None) -> str:
    return _LEVEL_BADGE_CLASSES.get(class_level, "badge-secondary")


def exam_badge_class(exam_type: str | None) -> str:
    return _EXAM_BADGE_CLASSES.get(exam_type, "badge-secondary")


class University(db.Model):
    """Platformda kayıtlı üniversiteler."""
    __tablename__ = 'universities'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), unique=True, nullable=False, index=True)
    city = db.Column(db.String(80), nullable=True)
    short_name = db.Column(db.String(40), nullable=True)
    created_at = db.Column(db.DateTime, default=get_utc_now)

    faculties = db.relationship(
        'Faculty',
        backref='university',
        cascade='all, delete-orphan',
        order_by='Faculty.name.asc()',
        lazy=True
    )

    def __repr__(self):
        return f"<University {self.id}: {self.name}>"


class Faculty(db.Model):
    """Üniversitelere bağlı fakülteler."""
    __tablename__ = 'faculties'
    __table_args__ = (
        db.UniqueConstraint('university_id', 'name', name='uq_faculty_uni_name'),
    )

    id = db.Column(db.Integer, primary_key=True)
    university_id = db.Column(
        db.Integer,
        db.ForeignKey('universities.id', ondelete='CASCADE'),
        nullable=False,
        index=True
    )
    name = db.Column(db.String(150), nullable=False, index=True)

    departments = db.relationship(
        'Department',
        backref='faculty',
        cascade='all, delete-orphan',
        order_by='Department.name.asc()',
        lazy=True
    )

    def __repr__(self):
        return f"<Faculty {self.id}: {self.name}>"


class Department(db.Model):
    """Fakültelere bağlı bölümler."""
    __tablename__ = 'departments'
    __table_args__ = (
        db.UniqueConstraint('faculty_id', 'name', name='uq_dept_fac_name'),
    )

    id = db.Column(db.Integer, primary_key=True)
    faculty_id = db.Column(
        db.Integer,
        db.ForeignKey('faculties.id', ondelete='CASCADE'),
        nullable=False,
        index=True
    )
    name = db.Column(db.String(150), nullable=False, index=True)
    bologna_key = db.Column(db.String(40), nullable=True)

    def __repr__(self):
        return f"<Department {self.id}: {self.name}>"


class User(db.Model):
    """E-posta ve telefon numarası gerektirmeyen öğrenci kullanıcı hesapları."""
    __tablename__ = 'users'

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False, index=True)
    username_lower = db.Column(db.String(50), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    first_name = db.Column(db.String(80), nullable=False)
    last_name = db.Column(db.String(80), nullable=False)
    birth_date = db.Column(db.Date, nullable=False)
    university = db.Column(db.String(150), nullable=False, index=True)
    faculty = db.Column(db.String(150), nullable=False, index=True)
    department = db.Column(db.String(150), nullable=False, index=True)
    class_level = db.Column(db.Integer, nullable=False)  # 0: Hazırlık, 1..6: Sınıf
    download_credits = db.Column(db.Integer, default=0, nullable=False)
    first_upload_bonus_granted = db.Column(db.Boolean, default=False, nullable=False)
    first_upload_note_id = db.Column(db.Integer, nullable=True)
    review_credit_count = db.Column(db.Integer, default=0, nullable=False)
    role = db.Column(db.String(20), default='student', nullable=False, index=True)  # 'student' | 'moderator'
    mod_university = db.Column(db.String(150), nullable=True)
    mod_faculty = db.Column(db.String(150), nullable=True)
    mod_department = db.Column(db.String(150), nullable=True)
    security_question = db.Column(db.String(60), nullable=True)
    security_answer_hash = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, default=get_utc_now)

    @property
    def security_question_label(self) -> str:
        return SECURITY_QUESTIONS.get(self.security_question or '', '')

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def class_level_label(self) -> str:
        if self.class_level == 0:
            return "Hazırlık"
        return f"{self.class_level}. Sınıf"

    @property
    def formatted_birth_date(self) -> str:
        return format_turkish_datetime(self.birth_date)

    @property
    def formatted_created_at(self) -> str:
        return format_turkish_datetime(self.created_at, month_year_only=True)

    @property
    def uploaded_notes_count(self) -> int:
        return len(self.notes) if self.notes else 0

    @property
    def approved_notes_count(self) -> int:
        if not self.notes:
            return 0
        return sum(1 for n in self.notes if n.is_approved)

    @property
    def is_moderator(self) -> bool:
        return (self.role or 'student') == 'moderator'

    @property
    def mod_scope_label(self) -> str:
        if not self.is_moderator:
            return ""
        parts = [p for p in (self.mod_university, self.mod_faculty, self.mod_department) if p]
        return " • ".join(parts)

    @property
    def can_download(self) -> bool:
        return (self.download_credits or 0) >= 1

    def __repr__(self):
        return f"<User {self.id}: @{self.username}>"


class Note(db.Model):
    __tablename__ = 'notes'

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    university = db.Column(db.String(150), default='Selçuk Üniversitesi', nullable=False, index=True)
    faculty = db.Column(db.String(150), default='Teknoloji Fakültesi', nullable=False, index=True)
    department = db.Column(db.String(150), default='Bilgisayar Mühendisliği', nullable=False, index=True)
    course_code = db.Column(db.String(20), nullable=False, index=True)
    course_name = db.Column(db.String(150), nullable=False)
    class_level = db.Column(db.Integer, nullable=False, index=True)  # 1..6
    exam_type = db.Column(db.String(20), nullable=False, index=True)   # Vize, Final, Genel
    file_path = db.Column(db.String(300), nullable=False)             # storage içindeki dosya adı
    file_type = db.Column(db.String(10), nullable=False, default='pdf')
    file_size = db.Column(db.Integer, default=0)                      # Bayt cinsinden boyut
    page_count = db.Column(db.Integer, default=1, nullable=False)
    file_hash = db.Column(db.String(64), nullable=True, index=True)
    thumb_path = db.Column(db.String(300), nullable=True)
    description = db.Column(db.Text, nullable=True)                   # İsteğe bağlı ek açıklama
    download_count = db.Column(db.Integer, default=0)
    upvotes = db.Column(db.Integer, default=0)
    downvotes = db.Column(db.Integer, default=0)
    report_count = db.Column(db.Integer, default=0)
    is_approved = db.Column(db.Boolean, default=False, nullable=False, index=True)
    credit_awarded = db.Column(db.Boolean, default=False, nullable=False)
    fulfilled_request_id = db.Column(
        db.Integer,
        db.ForeignKey('note_requests.id', ondelete='SET NULL'),
        nullable=True,
        index=True
    )
    user_id = db.Column(
        db.Integer,
        db.ForeignKey('users.id', ondelete='SET NULL'),
        nullable=True,
        index=True
    )
    created_at = db.Column(db.DateTime, default=get_utc_now)

    uploader = db.relationship('User', backref=db.backref('notes', lazy=True))

    def __init__(
        self, title, course_code, course_name, class_level, exam_type,
        file_path, file_type='pdf', file_size=0, description=None,
        download_count=0, upvotes=0, downvotes=0, report_count=0,
        is_approved=False, department='Bilgisayar Mühendisliği', created_at=None,
        page_count=1, file_hash=None, thumb_path=None, fulfilled_request_id=None,
        university='Selçuk Üniversitesi', faculty='Teknoloji Fakültesi', user_id=None,
        credit_awarded=False
    ):
        self.title = title
        self.university = university or 'Selçuk Üniversitesi'
        self.faculty = faculty or 'Teknoloji Fakültesi'
        self.department = department
        self.course_code = course_code
        self.course_name = course_name
        self.class_level = class_level
        self.exam_type = exam_type
        self.file_path = file_path
        self.file_type = file_type or 'pdf'
        self.file_size = file_size
        self.page_count = page_count or 1
        self.file_hash = file_hash
        self.thumb_path = thumb_path
        self.description = description
        self.download_count = download_count
        self.upvotes = upvotes
        self.downvotes = downvotes
        self.report_count = report_count
        self.is_approved = is_approved
        self.credit_awarded = credit_awarded
        self.fulfilled_request_id = fulfilled_request_id
        self.user_id = user_id
        if created_at is not None:
            self.created_at = created_at

    @property
    def file_count(self) -> int:
        return len(self.files) if self.files else 1

    @property
    def score(self):
        """Net beğeni skoru (Faydalı - Yetersiz)"""
        return self.upvotes - self.downvotes

    @property
    def formatted_size(self):
        """İnsan tarafından okunabilir dosya boyutu (KB / MB)"""
        return format_byte_size(self.file_size)

    @property
    def formatted_date(self):
        """Türkçe formatında Ay ve Yıl çıktısı"""
        return format_turkish_datetime(self.created_at, month_year_only=True)

    @property
    def badge_class_for_level(self):
        return level_badge_class(self.class_level)

    @property
    def badge_class_for_exam(self):
        return exam_badge_class(self.exam_type)

    def to_dict(self):
        return {
            'id': self.id,
            'title': self.title,
            'university': self.university,
            'faculty': self.faculty,
            'department': self.department,
            'course_code': self.course_code,
            'course_name': self.course_name,
            'class_level': self.class_level,
            'exam_type': self.exam_type,
            'file_type': self.file_type,
            'file_size': self.formatted_size,
            'page_count': self.page_count or 1,
            'file_count': self.file_count,
            'files': [f.to_dict() for f in self.files] if self.files else [],
            'has_thumbnail': bool(self.thumb_path),
            'thumbnail_url': f"/thumbnail/{self.id}" if self.thumb_path else None,
            'download_count': self.download_count,
            'upvotes': self.upvotes,
            'downvotes': self.downvotes,
            'score': self.score,
            'report_count': self.report_count,
            'is_approved': self.is_approved,
            'created_at': self.formatted_date,
            'description': self.description or "",
            'uploader_name': f"@{self.uploader.username}" if self.uploader else None,
            'comment_count': len(self.comments) if hasattr(self, 'comments') else 0
        }

    def __repr__(self):
        return f"<Note {self.id}: {self.course_code} - {self.title}>"


class NoteFile(db.Model):
    """Bir not paketinin içindeki bireysel PDF dosyaları (tekil veya çoklu PDF)."""
    __tablename__ = 'note_files'

    id = db.Column(db.Integer, primary_key=True)
    note_id = db.Column(db.Integer, db.ForeignKey('notes.id', ondelete='CASCADE'), nullable=False, index=True)
    original_name = db.Column(db.String(255), nullable=False)
    file_path = db.Column(db.String(300), nullable=False)
    file_size = db.Column(db.Integer, default=0)
    page_count = db.Column(db.Integer, default=1, nullable=False)
    sort_order = db.Column(db.Integer, default=0, nullable=False)

    note = db.relationship(
        'Note',
        backref=db.backref(
            'files',
            cascade='all, delete-orphan',
            order_by='NoteFile.sort_order.asc()',
            lazy=True
        )
    )

    @property
    def formatted_size(self):
        return format_byte_size(self.file_size)

    def to_dict(self):
        return {
            'id': self.id,
            'note_id': self.note_id,
            'original_name': self.original_name,
            'file_size': self.file_size,
            'formatted_size': self.formatted_size,
            'page_count': self.page_count or 1,
            'sort_order': self.sort_order,
        }

    def __repr__(self):
        return f"<NoteFile {self.id} on Note {self.note_id}: {self.original_name}>"


class Comment(db.Model):
    """Notlara yapılan öğrenci yorum ve değerlendirmeleri."""
    __tablename__ = 'comments'

    id = db.Column(db.Integer, primary_key=True)
    note_id = db.Column(db.Integer, db.ForeignKey('notes.id', ondelete='CASCADE'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    author_name = db.Column(db.String(100), default='Anonim Öğrenci', nullable=False)
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=get_utc_now)

    note = db.relationship('Note', backref=db.backref('comments', cascade='all, delete-orphan', lazy=True))
    user = db.relationship('User', lazy=True)

    def __init__(self, note_id, content, author_name='Anonim Öğrenci', created_at=None, user_id=None):
        self.note_id = note_id
        self.content = content
        self.author_name = author_name or 'Anonim Öğrenci'
        self.user_id = user_id
        if created_at is not None:
            self.created_at = created_at

    @property
    def display_author(self) -> str:
        if self.user:
            return f"@{self.user.username}"
        return self.author_name or 'Anonim Öğrenci'

    @property
    def formatted_date(self):
        return format_turkish_datetime(self.created_at, month_year_only=True)

    def to_dict(self):
        return {
            'id': self.id,
            'note_id': self.note_id,
            'author_name': self.display_author,
            'content': self.content,
            'created_at': self.formatted_date
        }

    def __repr__(self):
        return f"<Comment {self.id} on Note {self.note_id}>"


class NoteReport(db.Model):
    """Hatalı / uygunsuz içerik şikayet detay kayıtları."""
    __tablename__ = 'note_reports'

    id = db.Column(db.Integer, primary_key=True)
    note_id = db.Column(db.Integer, db.ForeignKey('notes.id', ondelete='CASCADE'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    reason = db.Column(db.String(150), nullable=False)
    details = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=get_utc_now)

    note = db.relationship(
        'Note',
        backref=db.backref(
            'reports',
            cascade='all, delete-orphan',
            order_by='NoteReport.created_at.desc()',
            lazy=True
        )
    )

    @property
    def formatted_date(self):
        return format_turkish_datetime(self.created_at, month_year_only=True)

    def __repr__(self):
        return f"<NoteReport {self.id} on Note {self.note_id}: {self.reason}>"


class NoteRequest(db.Model):
    """Öğrencilerin aradığı ders notları için istek panosu."""
    __tablename__ = 'note_requests'

    id = db.Column(db.Integer, primary_key=True)
    university = db.Column(db.String(150), default='Selçuk Üniversitesi', nullable=False, index=True)
    faculty = db.Column(db.String(150), default='Teknoloji Fakültesi', nullable=False, index=True)
    department = db.Column(db.String(150), nullable=False, index=True)
    course_code = db.Column(db.String(20), nullable=False, index=True)
    course_name = db.Column(db.String(150), nullable=False)
    class_level = db.Column(db.Integer, nullable=False, index=True)
    exam_type = db.Column(db.String(20), default='Genel', nullable=False)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    requester_name = db.Column(db.String(80), default='Anonim Öğrenci', nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    want_count = db.Column(db.Integer, default=1, nullable=False)
    is_fulfilled = db.Column(db.Boolean, default=False, nullable=False, index=True)
    fulfilled_note_id = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=get_utc_now)

    user = db.relationship('User', lazy=True)

    @property
    def display_requester(self) -> str:
        if self.user:
            return f"@{self.user.username}"
        return self.requester_name or 'Anonim Öğrenci'

    @property
    def formatted_date(self):
        return format_turkish_datetime(self.created_at, month_year_only=True)

    @property
    def badge_class_for_level(self):
        return level_badge_class(self.class_level)

    @property
    def badge_class_for_exam(self):
        return exam_badge_class(self.exam_type)

    def to_dict(self):
        return {
            'id': self.id,
            'university': self.university,
            'faculty': self.faculty,
            'department': self.department,
            'course_code': self.course_code,
            'course_name': self.course_name,
            'class_level': self.class_level,
            'exam_type': self.exam_type,
            'title': self.title,
            'description': self.description or "",
            'requester_name': self.display_requester,
            'want_count': self.want_count,
            'is_fulfilled': self.is_fulfilled,
            'fulfilled_note_id': self.fulfilled_note_id,
            'created_at': self.formatted_date,
        }

    def __repr__(self):
        return f"<NoteRequest {self.id}: {self.course_code} - {self.title}>"


class UserDownload(db.Model):
    """Kullanıcının kredi harcayarak açtığı/indirdiği not kayıtları (aynı notta tekrar hak düşmez)."""
    __tablename__ = 'user_downloads'
    __table_args__ = (
        db.UniqueConstraint('user_id', 'note_id', name='uq_user_note_download'),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    note_id = db.Column(db.Integer, db.ForeignKey('notes.id', ondelete='CASCADE'), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=get_utc_now)


class CreditTransaction(db.Model):
    """Öğrencilerin indirme hakkı (kredi) kazanım ve harcama geçmişi."""
    __tablename__ = 'credit_transactions'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    delta = db.Column(db.Integer, nullable=False)
    reason = db.Column(db.String(200), nullable=False)
    note_id = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=get_utc_now)

    @property
    def formatted_date(self) -> str:
        return format_turkish_datetime(self.created_at, include_time=True)


class Course(db.Model):
    """Tüm fakülteler ve üniversiteler için dinamik ders havuzu ve öğrenci ders önerileri."""
    __tablename__ = 'courses'

    id = db.Column(db.Integer, primary_key=True)
    university = db.Column(db.String(150), default='Selçuk Üniversitesi', nullable=False, index=True)
    faculty = db.Column(db.String(150), default='Teknoloji Fakültesi', nullable=False, index=True)
    department = db.Column(db.String(150), nullable=False, index=True)
    code = db.Column(db.String(30), default='GENEL', nullable=False, index=True)
    name = db.Column(db.String(150), nullable=False, index=True)
    class_level = db.Column(db.Integer, default=1, nullable=False)
    semester = db.Column(db.Integer, default=1, nullable=False)
    is_approved = db.Column(db.Boolean, default=True, nullable=False, index=True)
    suggested_by_user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    created_at = db.Column(db.DateTime, default=get_utc_now)

    def to_dict(self):
        return {
            'id': self.id,
            'university': self.university,
            'faculty': self.faculty,
            'department_name': self.department,
            'code': self.code,
            'name': self.name,
            'class_level': self.class_level,
            'semester': self.semester,
            'is_approved': self.is_approved,
            'akts': '-',
            'type': 'Topluluk / Müfredat Dersi',
        }


class Bookmark(db.Model):
    """Kullanıcıların favori / kaydedilen notları."""
    __tablename__ = 'bookmarks'
    __table_args__ = (
        db.UniqueConstraint('user_id', 'note_id', name='uq_user_bookmark'),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    note_id = db.Column(db.Integer, db.ForeignKey('notes.id', ondelete='CASCADE'), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=get_utc_now)

    note = db.relationship('Note', backref=db.backref('bookmarks', cascade='all, delete-orphan', lazy=True))


class ExamSchedule(db.Model):
    """Öğrencilerin takip ettiği yaklaşan ders ve sınav takvimi."""
    __tablename__ = 'exam_schedules'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    course_code = db.Column(db.String(30), nullable=True)
    course_name = db.Column(db.String(150), nullable=False)
    exam_type = db.Column(db.String(30), default='Vize', nullable=False)
    exam_date = db.Column(db.Date, nullable=False, index=True)
    notes = db.Column(db.String(300), nullable=True)
    created_at = db.Column(db.DateTime, default=get_utc_now)

    @property
    def days_remaining(self) -> int:
        return (self.exam_date - date.today()).days

    @property
    def formatted_exam_date(self) -> str:
        return format_turkish_datetime(self.exam_date)


class Notification(db.Model):
    """Kullanıcı bildirimleri (not onayı, sınav dersine yeni not, istek karşılama, moderatör yetkisi)."""
    __tablename__ = 'notifications'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    kind = db.Column(db.String(30), default='info', nullable=False)
    title = db.Column(db.String(150), nullable=False)
    message = db.Column(db.Text, nullable=False)
    link_url = db.Column(db.String(300), nullable=True)
    is_read = db.Column(db.Boolean, default=False, nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=get_utc_now)

    @property
    def formatted_date(self) -> str:
        return format_turkish_datetime(self.created_at, include_time=True)


class NoteVote(db.Model):
    """Kullanıcı bazlı tekilleştirilmiş not faydalı / yetersiz oyları."""
    __tablename__ = 'note_votes'
    __table_args__ = (
        db.UniqueConstraint('user_id', 'note_id', name='uq_user_note_vote'),
    )

    id = db.Column(db.Integer, primary_key=True)
    note_id = db.Column(db.Integer, db.ForeignKey('notes.id', ondelete='CASCADE'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    vote_type = db.Column(db.String(10), nullable=False)  # 'up' | 'down'
    created_at = db.Column(db.DateTime, default=get_utc_now)


class NoteRequestWant(db.Model):
    """Kullanıcı bazlı tekilleştirilmiş 'Ben de Arıyorum' istek destekleri."""
    __tablename__ = 'note_request_wants'
    __table_args__ = (
        db.UniqueConstraint('user_id', 'request_id', name='uq_user_request_want'),
    )

    id = db.Column(db.Integer, primary_key=True)
    request_id = db.Column(db.Integer, db.ForeignKey('note_requests.id', ondelete='CASCADE'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=get_utc_now)


class RateLimitEvent(db.Model):
    """Çoklu worker uyumlu veritabanı tabanlı rate-limit ve brute-force kayıtları."""
    __tablename__ = 'rate_limit_events'

    id = db.Column(db.Integer, primary_key=True)
    bucket = db.Column(db.String(40), nullable=False, index=True)
    actor_key = db.Column(db.String(100), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=get_utc_now, nullable=False, index=True)
