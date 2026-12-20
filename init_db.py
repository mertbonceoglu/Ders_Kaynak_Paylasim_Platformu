"""
Veritabanı Kurulum ve Güncelleme Betiği (init_db.py)
Kullanım:
    python init_db.py          -> Eksik tabloları/kolonları ekler ve mevcut PDF meta verilerini doldurur.
    python init_db.py --reset  -> Veritabanını tamamen sıfırlar ve şemayı baştan oluşturur.
"""

import hashlib
import io
import os
import sys
from sqlalchemy import inspect, text

from models import db, Note, NoteFile


def ensure_schema(app) -> None:
    """SQLite ve PostgreSQL için mevcut tablolardaki eksik kolonları güvenle ekler."""
    with app.app_context():
        db.create_all()
        inspector = inspect(db.engine)
        dialect = db.engine.dialect.name
        bool_true = "1" if dialect == "sqlite" else "TRUE"
        bool_false = "0" if dialect == "sqlite" else "FALSE"

        table_migrations = {
            'notes': [
                ('is_approved', f"ALTER TABLE notes ADD COLUMN is_approved BOOLEAN DEFAULT {bool_true} NOT NULL"),
                ('credit_awarded', f"ALTER TABLE notes ADD COLUMN credit_awarded BOOLEAN DEFAULT {bool_false} NOT NULL"),
                ('university', "ALTER TABLE notes ADD COLUMN university VARCHAR(150) DEFAULT 'Selçuk Üniversitesi' NOT NULL"),
                ('faculty', "ALTER TABLE notes ADD COLUMN faculty VARCHAR(150) DEFAULT 'Teknoloji Fakültesi' NOT NULL"),
                ('department', "ALTER TABLE notes ADD COLUMN department VARCHAR(150) DEFAULT 'Bilgisayar Mühendisliği' NOT NULL"),
                ('page_count', "ALTER TABLE notes ADD COLUMN page_count INTEGER DEFAULT 1 NOT NULL"),
                ('file_hash', "ALTER TABLE notes ADD COLUMN file_hash VARCHAR(64)"),
                ('thumb_path', "ALTER TABLE notes ADD COLUMN thumb_path VARCHAR(300)"),
                ('fulfilled_request_id', "ALTER TABLE notes ADD COLUMN fulfilled_request_id INTEGER"),
                ('user_id', "ALTER TABLE notes ADD COLUMN user_id INTEGER"),
            ],
            'users': [
                ('download_credits', "ALTER TABLE users ADD COLUMN download_credits INTEGER DEFAULT 0 NOT NULL"),
                ('first_upload_bonus_granted', f"ALTER TABLE users ADD COLUMN first_upload_bonus_granted BOOLEAN DEFAULT {bool_false} NOT NULL"),
                ('first_upload_note_id', "ALTER TABLE users ADD COLUMN first_upload_note_id INTEGER"),
                ('review_credit_count', "ALTER TABLE users ADD COLUMN review_credit_count INTEGER DEFAULT 0 NOT NULL"),
                ('role', "ALTER TABLE users ADD COLUMN role VARCHAR(20) DEFAULT 'student' NOT NULL"),
                ('mod_university', "ALTER TABLE users ADD COLUMN mod_university VARCHAR(150)"),
                ('mod_faculty', "ALTER TABLE users ADD COLUMN mod_faculty VARCHAR(150)"),
                ('mod_department', "ALTER TABLE users ADD COLUMN mod_department VARCHAR(150)"),
                ('security_question', "ALTER TABLE users ADD COLUMN security_question VARCHAR(60)"),
                ('security_answer_hash', "ALTER TABLE users ADD COLUMN security_answer_hash VARCHAR(255)"),
            ],
            'note_requests': [
                ('university', "ALTER TABLE note_requests ADD COLUMN university VARCHAR(150) DEFAULT 'Selçuk Üniversitesi' NOT NULL"),
                ('faculty', "ALTER TABLE note_requests ADD COLUMN faculty VARCHAR(150) DEFAULT 'Teknoloji Fakültesi' NOT NULL"),
                ('user_id', "ALTER TABLE note_requests ADD COLUMN user_id INTEGER"),
            ],
            'comments': [
                ('user_id', "ALTER TABLE comments ADD COLUMN user_id INTEGER"),
            ],
            'note_reports': [
                ('user_id', "ALTER TABLE note_reports ADD COLUMN user_id INTEGER"),
            ],
        }

        added = []
        for table_name, migrations in table_migrations.items():
            if not inspector.has_table(table_name):
                continue
            existing_cols = {col['name'] for col in inspector.get_columns(table_name)}
            for col_name, ddl in migrations:
                if col_name not in existing_cols:
                    try:
                        with db.engine.begin() as conn:
                            conn.execute(text(ddl))
                        added.append(f"{table_name}.{col_name}")
                    except Exception as exc:
                        app.logger.warning(f"[MİGRASYON] Kolon atlandı ({table_name}.{col_name}): {exc}")

        if added:
            app.logger.info(f"[MİGRASYON] Eklenen kolonlar: {', '.join(added)}")

        try:
            from academic_catalog import seed_academic_catalog
            seed_academic_catalog()
        except Exception as exc:
            db.session.rollback()
            app.logger.warning(f"[KATALOG] Tohumlama yarış durumu atlandı: {exc}")


def backfill_existing_pdf_metadata(app) -> int:
    """Yerelde kayıtlı mevcut PDF notlarının sayfa sayısı, SHA-256 ve ilk sayfa küçük resmini üretir."""
    from pypdf import PdfReader
    from PIL import Image
    import pypdfium2 as pdfium
    import storage

    updated = 0
    with app.app_context():
        notes = Note.query.all()
        for note in notes:
            if note.file_type != 'pdf':
                continue
            local_path = os.path.join(app.config['UPLOAD_FOLDER'], note.file_path)
            if not os.path.isfile(local_path):
                continue

            needs_hash = not note.file_hash
            needs_pages = not note.page_count or note.page_count <= 1
            needs_thumb = not note.thumb_path or not os.path.isfile(
                os.path.join(app.config['UPLOAD_FOLDER'], note.thumb_path)
            )

            if not (needs_hash or needs_pages or needs_thumb) and len(note.files) > 0:
                continue

            if needs_hash or needs_pages or needs_thumb:
                with open(local_path, 'rb') as f:
                    raw_bytes = f.read()

                if needs_hash:
                    note.file_hash = hashlib.sha256(raw_bytes).hexdigest()

                if needs_pages:
                    try:
                        reader = PdfReader(io.BytesIO(raw_bytes), strict=False)
                        note.page_count = max(1, len(reader.pages))
                    except Exception:
                        note.page_count = note.page_count or 1

                if needs_thumb:
                    try:
                        pdf_doc = pdfium.PdfDocument(raw_bytes)
                        if len(pdf_doc) > 0:
                            page = pdf_doc[0]
                            bitmap = page.render(scale=1.2)
                            pil_img = bitmap.to_pil().convert('RGB')
                            pil_img.thumbnail((480, 640), Image.Resampling.LANCZOS)
                            thumb_buf = io.BytesIO()
                            pil_img.save(thumb_buf, format='WEBP', quality=80)
                            thumb_name = f"thumb_{os.path.splitext(note.file_path)[0]}.webp"
                            storage.save_file_bytes(app, thumb_name, thumb_buf.getvalue(), 'image/webp')
                            note.thumb_path = thumb_name
                        pdf_doc.close()
                    except Exception as exc:
                        app.logger.warning(f"Thumbnail üretilemedi (Note #{note.id}): {exc}")

            if len(note.files) == 0:
                orig = note.file_path.split('_', 1)[1] if '_' in note.file_path else note.file_path
                db.session.add(NoteFile(
                    note_id=note.id,
                    original_name=orig,
                    file_path=note.file_path,
                    file_size=note.file_size or os.path.getsize(local_path),
                    page_count=note.page_count or 1,
                    sort_order=0,
                ))

            updated += 1

        if updated:
            db.session.commit()
    return updated


def init_database(reset=False):
    from app import app
    with app.app_context():
        if reset:
            print("[UYARI] Veritabanı sıfırlanıyor (Drop all)...")
            db.drop_all()
            print("[BİLGİ] Tablolar yeniden oluşturuluyor...")
            db.create_all()
            from academic_catalog import seed_academic_catalog
            seed_academic_catalog()
            print("[BAŞARILI] Veritabanı şeması ve akademik katalog tertemiz kuruldu.")
        else:
            ensure_schema(app)
            print("[BAŞARILI] Veritabanı şeması doğrulandı ve güncellendi.")
            updated = backfill_existing_pdf_metadata(app)
            if updated:
                print(f"[BİLGİ] {updated} adet mevcut notun PDF sayfa/küçük resim/hash verisi güncellendi.")

        count = Note.query.count()
        print(f"[DURUM] Veritabanında toplam {count} adet not bulunmaktadır.")


if __name__ == '__main__':
    reset_flag = '--reset' in sys.argv
    init_database(reset=reset_flag)
