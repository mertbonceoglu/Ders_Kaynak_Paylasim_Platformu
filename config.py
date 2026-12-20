import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


def _normalize_database_url(raw_url: str | None) -> str:
    """PostgreSQL bağlantı adreslerini SQLAlchemy + psycopg3 biçimine uyarlar."""
    if not raw_url:
        return 'sqlite:///' + os.path.join(BASE_DIR, 'database.db')
    url = raw_url.strip()
    if url.startswith('postgres://'):
        url = 'postgresql+psycopg://' + url[len('postgres://'):]
    elif url.startswith('postgresql://') and '+psycopg' not in url:
        url = 'postgresql+psycopg://' + url[len('postgresql://'):]
    return url


class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY', 'selcuk-ceng-topluma-hizmet-gizli-anahtar-2026')
    ADMIN_PASSWORD = os.environ.get('ADMIN_PASSWORD', 'selfsite')
    ADMIN_PASSWORD_HASH = os.environ.get('ADMIN_PASSWORD_HASH', '')
    CSRF_ENABLED = True

    _db_uri = _normalize_database_url(os.environ.get('DATABASE_URL'))
    SQLALCHEMY_DATABASE_URI = _db_uri
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        'pool_pre_ping': True,
        **({'connect_args': {'prepare_threshold': None}} if _db_uri.startswith('postgresql') else {}),
    }

    # Dosya Yükleme Ayarları (Yalnızca PDF - Tek seferde en fazla 20 PDF)
    UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')
    MAX_PDF_FILES = 20
    MAX_SINGLE_PDF_BYTES = 25 * 1024 * 1024  # Tekil PDF maks 25 MB
    MAX_CONTENT_LENGTH = 25 * 1024 * 1024    # Toplam yükleme maks 25 MB
    ALLOWED_PDF_EXTENSIONS = {'pdf'}

    # Supabase Storage (Canlı ortam kalıcı dosya depolama)
    SUPABASE_URL = os.environ.get('SUPABASE_URL', '').rstrip('/')
    SUPABASE_SERVICE_KEY = os.environ.get('SUPABASE_SERVICE_KEY', '').strip()
    SUPABASE_BUCKET = os.environ.get('SUPABASE_BUCKET', 'notes').strip() or 'notes'
