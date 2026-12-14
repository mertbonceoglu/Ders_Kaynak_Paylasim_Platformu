import io
import os
import shutil
import zipfile

# Testlerin yerel database.db dosyasına dokunmasını kesin olarak engelle
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'

import pytest
from PIL import Image
from pypdf import PdfWriter

from app import app, db, reset_admin_rate_limit
from models import (
    Note, NoteFile, Comment, NoteReport, NoteRequest,
    University, Faculty, Department, User,
    UserDownload, CreditTransaction, Course, Bookmark, ExamSchedule, Notification
)
from academic_catalog import seed_academic_catalog


def _register_user(
    client,
    username='ogrenci1',
    password='sifre123',
    first_name='Ahmet',
    last_name='Yılmaz',
    birth_date='2003-05-14',
    university='Selçuk Üniversitesi',
    faculty='Teknoloji Fakültesi',
    department='Bilgisayar Mühendisliği',
    class_level='2',
):
    return client.post('/kayit', data={
        'username': username,
        'password': password,
        'password_confirm': password,
        'first_name': first_name,
        'last_name': last_name,
        'birth_date': birth_date,
        'university': university,
        'faculty': faculty,
        'department': department,
        'class_level': class_level,
    }, follow_redirects=False)


def _make_valid_pdf_bytes(pages: int = 1) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _make_png_bytes(color=(20, 184, 166)) -> bytes:
    img = Image.new('RGB', (120, 160), color=color)
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    return buf.getvalue()


@pytest.fixture
def client():
    app.config['TESTING'] = True
    app.config['CSRF_ENABLED'] = False
    app.config['ADMIN_PASSWORD'] = 'test-guclu-sifre-99'
    app.config['ADMIN_PASSWORD_HASH'] = ''
    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
    app.config['UPLOAD_FOLDER'] = os.path.join(os.path.dirname(__file__), 'test_uploads')
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    reset_admin_rate_limit()

    with app.app_context():
        db.create_all()
        seed_academic_catalog()
        pdf_bytes = _make_valid_pdf_bytes(pages=2)
        sample_file = os.path.join(app.config['UPLOAD_FOLDER'], 'test_bil101.pdf')
        with open(sample_file, 'wb') as f:
            f.write(pdf_bytes)

        note = Note(
            title="İşletim Sistemleri Temel Notları",
            university="Selçuk Üniversitesi",
            faculty="Teknoloji Fakültesi",
            department="Bilgisayar Mühendisliği",
            course_code="BIL101",
            course_name="İŞLETİM SİSTEMLERİ",
            class_level=1,
            exam_type="Vize",
            file_path="test_bil101.pdf",
            file_type="pdf",
            file_size=len(pdf_bytes),
            page_count=2,
            description="Örnek test notu",
            download_count=10,
            upvotes=5,
            downvotes=1,
            report_count=0,
            is_approved=True
        )
        db.session.add(note)
        db.session.commit()

        yield app.test_client()

        db.session.remove()
        db.drop_all()
        if os.path.exists(app.config['UPLOAD_FOLDER']):
            shutil.rmtree(app.config['UPLOAD_FOLDER'], ignore_errors=True)


def test_index_page(client):
    response = client.get('/')
    assert response.status_code == 200
    assert "İŞLETİM SİSTEMLERİ".encode('utf-8') in response.data
    assert "İşletim Sistemleri Temel Notları".encode('utf-8') in response.data
    # Ana sayfa kartları sadeleştirilmiş olmalı (ders kodu, kırmızı PDF rozeti, bildir ve detay butonu yok)
    assert b"BIL101" not in response.data
    assert b"badge-file-pdf" not in response.data
    assert b"btn-report" not in response.data
    assert b"fa-circle-info" not in response.data
    card_html = response.data.split(b"note-card-body-link", 1)[1]
    idx_dept = card_html.index("Bilgisayar Mühendisliği".encode('utf-8'))
    idx_course = card_html.index("İŞLETİM SİSTEMLERİ".encode('utf-8'))
    idx_title = card_html.index("İşletim Sistemleri Temel Notları".encode('utf-8'))
    assert idx_dept < idx_course < idx_title


def test_index_filtering_and_turkish_search(client):
    res1 = client.get('/?class_level=1')
    assert res1.status_code == 200
    assert "İŞLETİM SİSTEMLERİ".encode('utf-8') in res1.data

    # Türkçe küçük harf ve ASCII karşılık arama
    res_tr = client.get('/?q=işletim')
    assert res_tr.status_code == 200
    assert "İŞLETİM SİSTEMLERİ".encode('utf-8') in res_tr.data

    res_ascii = client.get('/?q=isletim')
    assert res_ascii.status_code == 200
    assert "İŞLETİM SİSTEMLERİ".encode('utf-8') in res_ascii.data

    res2 = client.get('/?class_level=3')
    assert res2.status_code == 200
    assert "Eşleşen Ders Notu Bulunamadı".encode('utf-8') in res2.data


def test_list_view_and_pagination(client):
    res_list = client.get('/?view=list')
    assert res_list.status_code == 200
    assert "İŞLETİM SİSTEMLERİ".encode('utf-8') in res_list.data
    assert b"note-list-item" in res_list.data
    assert "Liste Görünümü".encode('utf-8') in res_list.data
    assert b"BIL101" not in res_list.data
    assert b"badge-file-pdf" not in res_list.data
    assert b"btn-report" not in res_list.data
    assert b"fa-circle-info" not in res_list.data
    assert b"note-list-thumb" not in res_list.data
    assert b"/thumbnail/" not in res_list.data
    list_html = res_list.data.split(b"note-list-body-link", 1)[1]
    idx_dept = list_html.index("Bilgisayar Mühendisliği".encode('utf-8'))
    idx_course = list_html.index("İŞLETİM SİSTEMLERİ".encode('utf-8'))
    idx_title = list_html.index("İşletim Sistemleri Temel Notları".encode('utf-8'))
    assert idx_dept < idx_course < idx_title

    res_cards = client.get('/?view=cards&page=1')
    assert res_cards.status_code == 200
    assert b"notes-grid-4" in res_cards.data


def test_upload_page_and_stats_page(client):
    # Giriş yapılmadan /not-yukle sayfası giriş ekranına yönlendirmeli
    guest_up = client.get('/not-yukle', follow_redirects=False)
    assert guest_up.status_code == 302
    assert '/giris' in guest_up.headers['Location']

    _register_user(client)
    res_up = client.get('/not-yukle')
    assert res_up.status_code == 200
    assert "Ders Notu & Kaynak Paylaş".encode('utf-8') in res_up.data
    assert "Genel Ders Notu".encode('utf-8') in res_up.data
    assert "Maks. 25 MB".encode('utf-8') in res_up.data
    assert b"50 MB" not in res_up.data
    assert b"100 MB" not in res_up.data

    res_st = client.get('/istatistikler')
    assert res_st.status_code == 200
    assert b"Platform & Havuz" in res_st.data
    assert b"BIL101" in res_st.data


def test_api_upload_valid_pdf_and_duplicate_hash_block(client):
    pdf_content = _make_valid_pdf_bytes(pages=3)
    data = {
        'title': 'Veri Yapıları Final Özeti',
        'course_code': 'BIL201',
        'course_name': 'Veri Yapıları',
        'class_level': '2',
        'exam_type': 'Final',
        'description': 'Ağaçlar ve bağlı listeler konu özeti',
        'files': (io.BytesIO(pdf_content), 'veri_yapilari.pdf')
    }

    # Giriş yapmadan yükleme 401 dönmeli
    unauth_res = client.post('/api/upload', data=data, content_type='multipart/form-data')
    assert unauth_res.status_code == 401

    _register_user(client)
    data['files'] = (io.BytesIO(pdf_content), 'veri_yapilari.pdf')
    response = client.post('/api/upload', data=data, content_type='multipart/form-data')
    assert response.status_code == 201
    json_data = response.get_json()
    assert json_data['success'] is True
    assert json_data['page_count'] == 3
    assert json_data['download_unlocked'] is True

    # Aynı PDF tekrar yüklenmeye çalışıldığında 409 Conflict dönmeli
    dup_data = {
        'title': 'Kopya Veri Yapıları PDF',
        'course_code': 'BIL201',
        'course_name': 'Veri Yapıları',
        'class_level': '2',
        'exam_type': 'Final',
        'files': (io.BytesIO(pdf_content), 'kopya.pdf')
    }
    dup_res = client.post('/api/upload', data=dup_data, content_type='multipart/form-data')
    assert dup_res.status_code == 409
    assert dup_res.get_json()['success'] is False


def test_api_upload_rejects_images_and_non_pdf(client):
    """Görsel (.png/.jpg) dahil PDF dışındaki hiçbir dosya formatına izin verilmemelidir."""
    _register_user(client)
    img1 = _make_png_bytes((15, 118, 110))
    res = client.post('/api/upload', data={
        'title': 'Görsel Denemesi',
        'department': 'Bilgisayar Mühendisliği',
        'course_code': '3301151',
        'course_name': 'MATEMATİK-1',
        'class_level': '1',
        'exam_type': 'Vize',
        'files': (io.BytesIO(img1), 'not_foto.png')
    }, content_type='multipart/form-data')
    assert res.status_code == 400
    assert res.get_json()['success'] is False


def test_api_upload_multiple_pdfs_and_zip_download(client):
    """Tek seferde birden fazla PDF yükleme, ayrı önizleme, ZIP indirme ve toplu silme testi."""
    _register_user(client)
    pdf1 = _make_valid_pdf_bytes(pages=2)
    pdf2 = _make_valid_pdf_bytes(pages=3)
    pdf3 = _make_valid_pdf_bytes(pages=1)

    res = client.post('/api/upload', data={
        'title': 'Hafta 1-3 Slayt Paketi',
        'university': 'Selçuk Üniversitesi',
        'faculty': 'Teknoloji Fakültesi',
        'department': 'Bilgisayar Mühendisliği',
        'course_code': '3301151',
        'course_name': 'MATEMATİK-1',
        'class_level': '1',
        'exam_type': 'Vize',
        'files': [
            (io.BytesIO(pdf1), 'hafta1.pdf'),
            (io.BytesIO(pdf2), 'hafta2.pdf'),
            (io.BytesIO(pdf3), 'hafta3.pdf'),
        ]
    }, content_type='multipart/form-data')
    assert res.status_code == 201
    payload = res.get_json()
    assert payload['success'] is True
    assert payload['file_count'] == 3
    assert payload['page_count'] == 6
    note_id = payload['note_id']

    # Admin onayı
    client.post('/admin/login', data={'password': 'test-guclu-sifre-99'})
    client.post(f'/admin/notes/{note_id}/approve')

    # Dosya listesi API'si
    files_res = client.get(f'/api/notes/{note_id}/files')
    assert files_res.status_code == 200
    files_json = files_res.get_json()
    assert files_json['file_count'] == 3
    second_file_id = files_json['files'][1]['id']

    # 2. PDF'i ayrı önizleme
    with client.get(f'/preview/{note_id}?file_id={second_file_id}') as prev2:
        assert prev2.status_code == 200
        assert prev2.data.startswith(b'%PDF-')

    # Tekil PDF indirme
    with client.get(f'/download/{note_id}/file/{second_file_id}') as single_dl:
        assert single_dl.status_code == 200
        assert single_dl.data.startswith(b'%PDF-')

    # Toplu ZIP indirme
    zip_res = client.get(f'/download/{note_id}')
    assert zip_res.status_code == 200
    assert 'application/zip' in zip_res.headers['Content-Type']
    zbuf = io.BytesIO(zip_res.data)
    assert zipfile.is_zipfile(zbuf)
    with zipfile.ZipFile(zbuf) as zf:
        names = zf.namelist()
        assert names == ['hafta1.pdf', 'hafta2.pdf', 'hafta3.pdf']

    # Admin silince tüm dosyalar diskten silinmeli
    with app.app_context():
        stored_paths = [nf.file_path for nf in NoteFile.query.filter_by(note_id=note_id).all()]
    client.post(f'/admin/notes/{note_id}/delete')
    for sp in stored_paths:
        assert not os.path.exists(os.path.join(app.config['UPLOAD_FOLDER'], sp))


def test_api_upload_more_than_20_pdfs_rejected(client):
    """Tek seferde 20'den fazla PDF gönderilirse 400 dönmelidir."""
    _register_user(client)
    pdf_bytes = _make_valid_pdf_bytes(pages=1)
    files_list = [(io.BytesIO(pdf_bytes), f'hafta_{i}.pdf') for i in range(21)]
    res = client.post('/api/upload', data={
        'title': '21 PDF Denemesi',
        'department': 'Bilgisayar Mühendisliği',
        'course_code': '3301151',
        'course_name': 'MATEMATİK-1',
        'class_level': '1',
        'exam_type': 'Genel',
        'files': files_list
    }, content_type='multipart/form-data')
    assert res.status_code == 400
    assert res.get_json()['success'] is False


def test_api_upload_enforces_25mb_limit(client):
    """Tekil ve toplam dosya yükleme sınırı 25 MB olmalıdır."""
    assert app.config['MAX_SINGLE_PDF_BYTES'] == 25 * 1024 * 1024
    assert app.config['MAX_CONTENT_LENGTH'] == 25 * 1024 * 1024

    _register_user(client)
    oversized_pdf = b'%PDF-1.4\n' + (b'0' * (25 * 1024 * 1024 + 1024))
    res = client.post('/api/upload', data={
        'title': '25 MB Üstü PDF Denemesi',
        'department': 'Bilgisayar Mühendisliği',
        'course_code': '3301151',
        'course_name': 'MATEMATİK-1',
        'class_level': '1',
        'exam_type': 'Genel',
        'files': (io.BytesIO(oversized_pdf), 'buyuk.pdf')
    }, content_type='multipart/form-data')
    assert res.status_code in (400, 413)
    payload = res.get_json()
    assert payload is not None
    assert payload['success'] is False
    assert '25 MB' in payload['message']


def test_api_upload_rejects_invalid_extension_and_fake_pdf(client):
    _register_user(client)
    bad_ext = {
        'title': 'Tehlikeli Dosya',
        'course_code': 'BIL101',
        'course_name': 'Programlama',
        'class_level': '1',
        'exam_type': 'Vize',
        'files': (io.BytesIO(b'MZmalicious'), 'script.exe')
    }
    res1 = client.post('/api/upload', data=bad_ext, content_type='multipart/form-data')
    assert res1.status_code == 400
    assert res1.get_json()['success'] is False

    fake_pdf = {
        'title': 'Sahte PDF',
        'course_code': 'BIL101',
        'course_name': 'Programlama',
        'class_level': '1',
        'exam_type': 'Vize',
        'files': (io.BytesIO(b'MZ-not-a-pdf-file'), 'sahte.pdf')
    }
    res2 = client.post('/api/upload', data=fake_pdf, content_type='multipart/form-data')
    assert res2.status_code == 400
    assert res2.get_json()['success'] is False


def test_unapproved_note_hidden_from_download_and_preview(client):
    _register_user(client)
    pdf_content = _make_valid_pdf_bytes(pages=1)
    upload_res = client.post('/api/upload', data={
        'title': 'Onaysız Gizli Not',
        'course_code': 'BIL202',
        'course_name': 'Algoritma Analizi',
        'class_level': '2',
        'exam_type': 'Vize',
        'files': (io.BytesIO(pdf_content), 'gizli.pdf')
    }, content_type='multipart/form-data')
    pending_id = upload_res.get_json()['note_id']

    # Normal kullanıcı onaylanmamış notu indiremez ve önizleyemez
    assert client.get(f'/download/{pending_id}').status_code == 404
    assert client.get(f'/preview/{pending_id}').status_code == 404
    assert client.post(f'/api/vote/{pending_id}', json={'vote_type': 'up'}).status_code == 404

    # Admin giriş yapınca önizleyebilir
    client.post('/admin/login', data={'password': 'test-guclu-sifre-99'})
    assert client.get(f'/preview/{pending_id}').status_code == 200


def test_api_vote_and_switch_and_remove(client):
    res_up = client.post('/api/vote/1', json={'vote_type': 'up'})
    assert res_up.status_code == 200
    assert res_up.get_json()['upvotes'] == 6

    # Oyu 'up'tan 'down'a değiştirme
    res_switch = client.post('/api/vote/1', json={'vote_type': 'down', 'previous_vote': 'up'})
    assert res_switch.status_code == 200
    data = res_switch.get_json()
    assert data['upvotes'] == 5
    assert data['downvotes'] == 2

    # Oyu geri alma
    res_remove = client.post('/api/vote/1', json={'vote_type': 'down', 'action': 'remove'})
    assert res_remove.status_code == 200
    assert res_remove.get_json()['downvotes'] == 1


def test_api_report_persists_reason_and_admin_clears(client):
    res = client.post('/api/report/1', json={
        'reason': 'Okunaksız veya Bozuk Belge',
        'details': '3. sayfa çok bulanık'
    })
    assert res.status_code == 200
    assert res.get_json()['report_count'] == 1

    with app.app_context():
        reps = NoteReport.query.filter_by(note_id=1).all()
        assert len(reps) == 1
        assert reps[0].reason == 'Okunaksız veya Bozuk Belge'
        assert reps[0].details == '3. sayfa çok bulanık'

    client.post('/admin/login', data={'password': 'test-guclu-sifre-99'})
    clear_res = client.post('/admin/notes/1/clear-reports', follow_redirects=True)
    assert clear_res.status_code == 200

    with app.app_context():
        note = db.session.get(Note, 1)
        assert note.report_count == 0
        assert NoteReport.query.filter_by(note_id=1).count() == 0


def test_download_note(client):
    _register_user(client)
    pdf_own = _make_valid_pdf_bytes(pages=1)
    up_res = client.post('/api/upload', data={
        'title': 'Kendi Paylaştığım Not',
        'university': 'Selçuk Üniversitesi',
        'faculty': 'Teknoloji Fakültesi',
        'department': 'Bilgisayar Mühendisliği',
        'course_code': '3301151',
        'course_name': 'MATEMATİK-1',
        'class_level': '1',
        'exam_type': 'Vize',
        'files': (io.BytesIO(pdf_own), 'kendi_notum.pdf')
    }, content_type='multipart/form-data')
    assert up_res.status_code == 201

    response = client.get('/download/1')
    assert response.status_code == 200
    assert response.data.startswith(b'%PDF-')

    with app.app_context():
        note = db.session.get(Note, 1)
        assert note.download_count == 11


def test_admin_login_rate_limit_and_open_redirect_protection(client):
    # Open redirect engeli
    res_redir = client.post(
        '/admin/login?next=https://evil.example.com',
        data={'password': 'test-guclu-sifre-99'},
        follow_redirects=False
    )
    assert res_redir.status_code == 302
    assert 'evil.example.com' not in res_redir.headers['Location']
    assert res_redir.headers['Location'].endswith('/admin')

    client.get('/admin/logout')
    for _ in range(5):
        client.post('/admin/login', data={'password': 'wrong'})
    res_limited = client.post('/admin/login', data={'password': 'test-guclu-sifre-99'})
    assert res_limited.status_code == 429


def test_admin_edit_and_approve_note(client):
    _register_user(client)
    pdf_content = _make_valid_pdf_bytes(pages=1)
    up_res = client.post('/api/upload', data={
        'title': 'Yanlış Başlık',
        'university': 'Selçuk Üniversitesi',
        'faculty': 'Teknoloji Fakültesi',
        'department': 'Bilgisayar Mühendisliği',
        'course_code': '3301151',
        'course_name': 'MATEMATİK-1',
        'class_level': '1',
        'exam_type': 'Vize',
        'files': (io.BytesIO(pdf_content), 'edit_test.pdf')
    }, content_type='multipart/form-data')
    nid = up_res.get_json()['note_id']

    client.post('/admin/login', data={'password': 'test-guclu-sifre-99'})
    edit_res = client.post(f'/admin/notes/{nid}/edit', data={
        'title': 'Düzeltilmiş Matematik-1 Vize Özeti',
        'university': 'Selçuk Üniversitesi',
        'faculty': 'Mühendislik',
        'department': 'Bilgisayar Mühendisliği',
        'course_code': '3301151',
        'course_name': 'MATEMATİK-1',
        'class_level': '1',
        'exam_type': 'Vize',
        'description': 'Düzenlendi',
        'approve_on_save': '1'
    }, follow_redirects=True)
    assert edit_res.status_code == 200

    with app.app_context():
        n = db.session.get(Note, nid)
        assert n.title == 'Düzeltilmiş Matematik-1 Vize Özeti'
        assert n.is_approved is True


def test_note_request_board_and_fulfillment_flow(client):
    _register_user(client)
    # 1. Not isteği oluştur
    req_res = client.post('/api/requests', json={
        'university': 'Selçuk Üniversitesi',
        'faculty': 'Teknoloji Fakültesi',
        'department': 'Bilgisayar Mühendisliği',
        'course_code': '3301352',
        'course_name': 'İŞLETİM SİSTEMLERİ',
        'class_level': '2',
        'exam_type': 'Final',
        'title': '2025 Final Öncesi Konu Özeti Aranıyor',
        'requester_name': 'Mehmet'
    })
    assert req_res.status_code == 201
    req_id = req_res.get_json()['request']['id']

    # 2. Ben de Arıyorum oyu
    want_res = client.post(f'/api/requests/{req_id}/want', json={'action': 'add'})
    assert want_res.status_code == 200
    assert want_res.get_json()['want_count'] == 2

    # 3. İsteğe bağlı not yükle
    pdf_content = _make_valid_pdf_bytes(pages=2)
    up_res = client.post('/api/upload', data={
        'title': '2025 Final Öncesi Konu Özeti',
        'university': 'Selçuk Üniversitesi',
        'faculty': 'Teknoloji Fakültesi',
        'department': 'Bilgisayar Mühendisliği',
        'course_code': '3301352',
        'course_name': 'İŞLETİM SİSTEMLERİ',
        'class_level': '2',
        'exam_type': 'Final',
        'request_id': str(req_id),
        'files': (io.BytesIO(pdf_content), 'os_final.pdf')
    }, content_type='multipart/form-data')
    assert up_res.status_code == 201
    note_id = up_res.get_json()['note_id']

    # 4. Admin onaylayınca istek karşılandı olmalı
    client.post('/admin/login', data={'password': 'test-guclu-sifre-99'})
    client.post(f'/admin/notes/{note_id}/approve')

    with app.app_context():
        req_obj = db.session.get(NoteRequest, req_id)
        assert req_obj.is_fulfilled is True
        assert req_obj.fulfilled_note_id == note_id

    page_res = client.get('/not-istekleri?status=fulfilled')
    assert page_res.status_code == 200
    assert "2025 Final Öncesi Konu Özeti Aranıyor".encode('utf-8') in page_res.data


def test_csrf_enforced_when_enabled(client):
    app.config['CSRF_ENABLED'] = True
    try:
        res = client.post('/api/vote/1', json={'vote_type': 'up'})
        assert res.status_code == 403
        assert res.get_json()['success'] is False
    finally:
        app.config['CSRF_ENABLED'] = False


def test_note_detail_and_comment_flow(client):
    res_detail = client.get('/not/1')
    assert res_detail.status_code == 200
    assert b"BIL101" in res_detail.data
    assert b"btn-report" in res_detail.data
    assert "Bu Derse Ait Diğer Kaynaklar".encode('utf-8') in res_detail.data
    assert "Şu anda bu derse ait başka bir kaynak bulunmuyor.".encode('utf-8') in res_detail.data

    redir_res = client.post('/api/notes/1/comment', data={
        'author_name': 'Test Ogrencisi',
        'content': 'Harika bir ozet, tesekkurler!'
    }, headers={'Accept': 'text/html'}, follow_redirects=False)
    assert redir_res.status_code == 302
    assert '/not/1#commentsSection' in redir_res.headers['Location']

    comment_res = client.get('/not/1')
    assert comment_res.status_code == 200
    assert 'text/html' in comment_res.headers['Content-Type']
    assert b"Harika bir ozet" in comment_res.data
    assert b"Test Ogrencisi" in comment_res.data
    # Anonim kullanıcı yorum silme butonunu görmemeli
    assert b"/admin/comments/" not in comment_res.data

    # Admin girişi yapınca not detayında yorum silme butonu görünmeli ve silince not sayfasına dönmeli
    client.post('/admin/login', data={'password': 'test-guclu-sifre-99'})
    admin_detail = client.get('/not/1')
    assert admin_detail.status_code == 200
    assert b"/admin/comments/" in admin_detail.data

    with app.app_context():
        cid = Comment.query.filter_by(note_id=1).first().id

    del_res = client.post(f'/admin/comments/{cid}/delete', data={
        'next': '/not/1#commentsSection'
    }, follow_redirects=False)
    assert del_res.status_code == 302
    assert '/not/1#commentsSection' in del_res.headers['Location']
    assert b"Harika bir ozet" not in client.get('/not/1').data


def test_related_notes_strictly_same_course(client):
    """'Bu Derse Ait Diğer Kaynaklar' yalnızca aynı ders kodundaki onaylı notları göstermelidir."""
    with app.app_context():
        other_course_note = Note(
            title="Farkli Dersin Notu",
            department="Bilgisayar Mühendisliği",
            course_code="BIL999",
            course_name="FARKLI DERS",
            class_level=2,
            exam_type="Final",
            file_path="test_bil101.pdf",
            file_type="pdf",
            file_size=100,
            is_approved=True,
        )
        same_course_note = Note(
            title="Ayni Dersin Ikinci Notu",
            department="Bilgisayar Mühendisliği",
            course_code="bil101",
            course_name="İŞLETİM SİSTEMLERİ",
            class_level=1,
            exam_type="Final",
            file_path="test_bil101.pdf",
            file_type="pdf",
            file_size=100,
            is_approved=True,
        )
        db.session.add(other_course_note)
        db.session.add(same_course_note)
        db.session.commit()

    res = client.get('/not/1')
    assert res.status_code == 200
    assert b"Ayni Dersin Ikinci Notu" in res.data
    assert b"Farkli Dersin Notu" not in res.data
    assert b"api.whatsapp.com" not in res.data
    assert b"2 Sayfa" in res.data


def test_month_year_date_format_and_ascii_download_filename(client):
    """Not/yorum/istek tarihleri yalnızca Ay + Yıl olmalı ve indirilen dosya adı Türkçe karakterleri korumalıdır."""
    from datetime import datetime, timezone
    from models import format_turkish_datetime

    sample_dt = datetime(2025, 11, 14, 9, 30, tzinfo=timezone.utc)
    assert format_turkish_datetime(sample_dt, month_year_only=True) == "Kasım 2025"

    with app.app_context():
        note = Note(
            title="Ayrık Matematik Özeti",
            department="Bilgisayar Mühendisliği",
            course_code="3301258",
            course_name="AYRIK MATEMATİK",
            class_level=1,
            exam_type="Vize",
            file_path="test_bil101.pdf",
            file_type="pdf",
            file_size=1234,
            page_count=5,
            is_approved=True,
            created_at=sample_dt,
        )
        db.session.add(note)
        db.session.commit()
        nid = note.id
        assert note.formatted_date == "Kasım 2025"

    res_home = client.get('/')
    assert res_home.status_code == 200
    assert "Kasım 2025".encode('utf-8') in res_home.data
    assert "14 Kasım 2025".encode('utf-8') not in res_home.data

    with client.get(f'/download/{nid}') as dl:
        # Misafir kullanıcı indirme sırasında giriş ekranına yönlendirilmelidir
        assert dl.status_code == 302
        assert '/giris' in dl.headers['Location']

    # Yönetici oturumu ile dosya adı doğrulaması
    client.post('/admin/login', data={'password': 'test-guclu-sifre-99'})
    with client.get(f'/download/{nid}') as dl_admin:
        assert dl_admin.status_code == 200
        disp = dl_admin.headers.get('Content-Disposition', '')
        assert 'Ayrik_Matematik_Ozeti.pdf' in disp


def test_admin_dashboard_shows_total_pdf_size(client):
    """Yönetici paneli tüm notların toplam PDF boyutunu ve dosya sayısını kota yüzdesi olmadan göstermelidir."""
    from app import format_storage_size

    with app.app_context():
        fixture_note = Note.query.first()
        fixture_size = fixture_note.file_size or 0

        pending_note = Note(
            title="Coklu PDF Bekleyen Not",
            department="Bilgisayar Mühendisliği",
            course_code="BIL202",
            course_name="VERİ YAPILARI",
            class_level=2,
            exam_type="Final",
            file_path="multi_1.pdf",
            file_type="pdf",
            file_size=1536 * 1024,
            page_count=10,
            is_approved=False,
        )
        db.session.add(pending_note)
        db.session.flush()
        db.session.add(NoteFile(
            note_id=pending_note.id,
            original_name="hafta1.pdf",
            file_path="multi_1.pdf",
            file_size=512 * 1024,
            page_count=4,
            sort_order=0,
        ))
        db.session.add(NoteFile(
            note_id=pending_note.id,
            original_name="hafta2.pdf",
            file_path="multi_2.pdf",
            file_size=1024 * 1024,
            page_count=6,
            sort_order=1,
        ))
        db.session.commit()

        expected_formatted = format_storage_size(fixture_size + 1536 * 1024)

    login_res = client.post('/admin/login', data={'password': 'test-guclu-sifre-99'})
    assert login_res.status_code == 302

    admin_res = client.get('/admin')
    assert admin_res.status_code == 200
    assert "Toplam PDF Boyutu".encode('utf-8') in admin_res.data
    assert expected_formatted.encode('utf-8') in admin_res.data
    assert "3 PDF dosyası".encode('utf-8') in admin_res.data
    assert b"1 GB" not in admin_res.data


def test_health_endpoint(client, monkeypatch):
    """Cronjob için eklenen /health ucu hafif olmalı ve geçici DB hatasında bile 200 dönmelidir."""
    res_get = client.get('/health')
    assert res_get.status_code == 200
    assert len(res_get.data) < 256
    assert res_get.get_json() == {'status': 'ok', 'db': 'ok'}

    res_head = client.head('/health')
    assert res_head.status_code == 200
    assert res_head.data == b""

    def _fail_execute(*args, **kwargs):
        raise RuntimeError("transient db error")

    monkeypatch.setattr(db.session, 'execute', _fail_execute)
    res_degraded = client.get('/health')
    assert res_degraded.status_code == 200
    assert res_degraded.get_json() == {'status': 'ok', 'db': 'degraded'}


def test_selcuk_catalog_has_all_24_faculties_and_departments(client):
    """Selçuk Üniversitesi tüm 24 fakültesi ve bölümleriyle katalogda yer almalıdır."""
    res = client.get('/api/catalog')
    assert res.status_code == 200
    data = res.get_json()
    assert data['success'] is True

    selcuk = next((u for u in data['universities'] if u['name'] == 'Selçuk Üniversitesi'), None)
    assert selcuk is not None
    assert len(selcuk['faculties']) == 24

    fac_map = {f['name']: [d['name'] for d in f['departments']] for f in selcuk['faculties']}
    assert 'Hukuk' in fac_map['Hukuk Fakültesi']
    assert 'Tıp' in fac_map['Tıp Fakültesi']
    assert 'Psikoloji' in fac_map['Edebiyat Fakültesi']
    assert 'Bilgisayar Mühendisliği' in fac_map['Teknoloji Fakültesi']
    assert 'Mekatronik Mühendisliği' in fac_map['Teknoloji Fakültesi']
    assert 'Yönetim Bilişim Sistemleri' in fac_map['Beyşehir Ali Akkanat İşletme Fakültesi']
    assert 'Gastronomi ve Mutfak Sanatları' in fac_map['Turizm Fakültesi']


def test_university_faculty_department_filters(client):
    """Ana sayfa ve /api/notes üniversite, fakülte ve bölüm filtrelemesi yapabilmelidir."""
    with app.app_context():
        law_note = Note(
            title='Anayasa Hukuku Ders Notu',
            university='Selçuk Üniversitesi',
            faculty='Hukuk Fakültesi',
            department='Hukuk',
            course_code='HUK101',
            course_name='ANAYASA HUKUKU',
            class_level=1,
            exam_type='Vize',
            file_path='test_bil101.pdf',
            file_type='pdf',
            file_size=500,
            is_approved=True,
        )
        other_uni_note = Note(
            title='Algoritma Tasarımı Özeti',
            university='Necmettin Erbakan Üniversitesi',
            faculty='Mühendislik Fakültesi',
            department='Bilgisayar Mühendisliği',
            course_code='NEU201',
            course_name='ALGORİTMA TASARIMI',
            class_level=2,
            exam_type='Final',
            file_path='test_bil101.pdf',
            file_type='pdf',
            file_size=600,
            is_approved=True,
        )
        db.session.add(law_note)
        db.session.add(other_uni_note)
        db.session.commit()

    res_law = client.get('/?university=Selçuk Üniversitesi&faculty=Hukuk Fakültesi&department=Hukuk')
    assert res_law.status_code == 200
    assert 'Anayasa Hukuku Ders Notu'.encode('utf-8') in res_law.data
    assert 'İşletim Sistemleri Temel Notları'.encode('utf-8') not in res_law.data
    assert 'Algoritma Tasarımı Özeti'.encode('utf-8') not in res_law.data

    api_res = client.get('/api/notes?university=Necmettin Erbakan Üniversitesi')
    assert api_res.status_code == 200
    api_json = api_res.get_json()
    assert api_json['count'] == 1
    assert api_json['notes'][0]['course_code'] == 'NEU201'


def test_admin_university_faculty_department_crud(client):
    """Yönetici panelinden yeni üniversite, fakülte ve bölüm eklenip silinebilmelidir."""
    client.post('/admin/login', data={'password': 'test-guclu-sifre-99'})

    # 1. Üniversite ekle
    res_uni = client.post('/admin/universities/add', data={
        'name': 'Ankara Üniversitesi',
        'city': 'Ankara',
        'short_name': 'AÜ',
    }, follow_redirects=False)
    assert res_uni.status_code == 302
    assert '#tab-catalog' in res_uni.headers['Location']

    with app.app_context():
        uni = University.query.filter_by(name='Ankara Üniversitesi').first()
        assert uni is not None
        uni_id = uni.id

    # 2. Fakülte ekle
    client.post('/admin/faculties/add', data={
        'university_id': str(uni_id),
        'name': 'Mühendislik Fakültesi',
    })
    with app.app_context():
        fac = Faculty.query.filter_by(university_id=uni_id, name='Mühendislik Fakültesi').first()
        assert fac is not None
        fac_id = fac.id

    # 3. Bölüm ekle
    client.post('/admin/departments/add', data={
        'faculty_id': str(fac_id),
        'name': 'Yapay Zeka ve Veri Mühendisliği',
    })
    with app.app_context():
        dept = Department.query.filter_by(faculty_id=fac_id, name='Yapay Zeka ve Veri Mühendisliği').first()
        assert dept is not None
        dept_id = dept.id

    # 4. Katalog API'sinde görünmeli
    cat_res = client.get('/api/catalog').get_json()
    ankara = next(u for u in cat_res['universities'] if u['name'] == 'Ankara Üniversitesi')
    assert ankara['faculties'][0]['departments'][0]['name'] == 'Yapay Zeka ve Veri Mühendisliği'

    # 5. Bölüm -> Fakülte -> Üniversite silme
    client.post(f'/admin/departments/{dept_id}/delete')
    client.post(f'/admin/faculties/{fac_id}/delete')
    client.post(f'/admin/universities/{uni_id}/delete')
    with app.app_context():
        assert db.session.get(University, uni_id) is None

    # Tek kalan üniversite (Selçuk Üniversitesi) silinememeli
    with app.app_context():
        selcuk_id = University.query.filter_by(name='Selçuk Üniversitesi').first().id
    client.post(f'/admin/universities/{selcuk_id}/delete')
    with app.app_context():
        assert db.session.get(University, selcuk_id) is not None


def test_user_register_login_logout_and_profile_no_email_phone(client):
    """Kayıt formu e-posta veya telefon istememeli; kişisel ve akademik bilgilerle hesap açılmalıdır."""
    reg_page = client.get('/kayit')
    assert reg_page.status_code == 200
    html_lower = reg_page.data.decode('utf-8').lower()
    assert 'type="email"' not in html_lower
    assert 'type="tel"' not in html_lower
    assert 'name="email"' not in html_lower
    assert 'name="phone"' not in html_lower

    reg_res = _register_user(
        client,
        username='Zeynep_42',
        password='gizliSifre42',
        first_name='Zeynep',
        last_name='Demir',
        birth_date='2004-02-20',
        university='Selçuk Üniversitesi',
        faculty='Hukuk Fakültesi',
        department='Hukuk',
        class_level='3',
    )
    assert reg_res.status_code == 302

    # Profilim sayfası
    prof_res = client.get('/profil')
    assert prof_res.status_code == 200
    assert 'Zeynep Demir'.encode('utf-8') in prof_res.data
    assert b'@Zeynep_42' in prof_res.data
    assert 'Hukuk Fakültesi'.encode('utf-8') in prof_res.data
    assert 'İndirme Hakkınız: 0 (Kilitli)'.encode('utf-8') in prof_res.data

    # Profil güncelleme
    upd_res = client.post('/profil', data={
        'first_name': 'Zeynep',
        'last_name': 'Kaya',
        'birth_date': '2004-02-20',
        'university': 'Selçuk Üniversitesi',
        'faculty': 'Edebiyat Fakültesi',
        'department': 'Psikoloji',
        'class_level': '4',
    }, follow_redirects=True)
    assert upd_res.status_code == 200
    assert 'Zeynep Kaya'.encode('utf-8') in upd_res.data
    assert 'Psikoloji'.encode('utf-8') in upd_res.data

    # Çıkış ve tekrar giriş (büyük/küçük harf duyarsız kullanıcı adı)
    client.get('/cikis')
    assert client.get('/profil', follow_redirects=False).status_code == 302

    bad_login = client.post('/giris', data={'username': 'zeynep_42', 'password': 'wrong'})
    assert bad_login.status_code == 401

    good_login = client.post('/giris', data={'username': 'zeynep_42', 'password': 'gizliSifre42'}, follow_redirects=False)
    assert good_login.status_code == 302
    assert client.get('/profil').status_code == 200


def test_download_and_preview_require_login_and_one_uploaded_note(client):
    """Ödev.com kuralı: Misafir ve 0 notu olan üye indiremez/önizleyemez; 1 not yükleyince açılır."""
    # 1. Misafir kullanıcı
    dl_guest = client.get('/download/1', follow_redirects=False)
    assert dl_guest.status_code == 302
    assert '/giris' in dl_guest.headers['Location']

    prev_guest = client.get('/preview/1')
    assert prev_guest.status_code == 401
    assert prev_guest.get_json()['reason'] == 'login_required'

    # 2. Yeni kayıt olmuş (0 notu olan) kullanıcı
    _register_user(client, username='yeni_uye')
    dl_zero = client.get('/download/1', follow_redirects=False)
    assert dl_zero.status_code == 302
    assert '/not-yukle' in dl_zero.headers['Location']

    prev_zero = client.get('/preview/1')
    assert prev_zero.status_code == 403
    assert prev_zero.get_json()['reason'] == 'insufficient_credits'

    # 3. İlk not yüklenince geçici +5 hak açılmalı ve indirme/önizleme çalışmalı
    pdf_bytes = _make_valid_pdf_bytes(pages=1)
    up_res = client.post('/api/upload', data={
        'title': 'Dayanışma Notu 1',
        'university': 'Selçuk Üniversitesi',
        'faculty': 'Hukuk Fakültesi',
        'department': 'Hukuk',
        'course_code': 'HUK102',
        'course_name': 'MEDENİ HUKUK',
        'class_level': '1',
        'exam_type': 'Vize',
        'files': (io.BytesIO(pdf_bytes), 'medeni.pdf')
    }, content_type='multipart/form-data')
    assert up_res.status_code == 201
    up_json = up_res.get_json()
    assert up_json['credits'] == 5
    uploaded_id = up_json['note_id']

    assert client.get('/preview/1').status_code == 200
    assert client.get('/download/1').status_code == 200

    # İlk indirme sonrası 4 hak kalmalı, aynı notu tekrar indirmede hak düşmemeli
    with app.app_context():
        u = User.query.filter_by(username='yeni_uye').first()
        assert u.download_credits == 4
    assert client.get('/download/1').status_code == 200
    with app.app_context():
        u = User.query.filter_by(username='yeni_uye').first()
        assert u.download_credits == 4

    # 4. Admin onaylanmamış ilk notu silerse geçici 5 hak geri alınmalı (max(0, 4-5) = 0)
    with app.app_context():
        note2 = Note(
            title='Başka Bir Onaylı Not',
            university='Selçuk Üniversitesi',
            faculty='Teknoloji Fakültesi',
            department='Bilgisayar Mühendisliği',
            course_code='BIL202',
            course_name='VERİ YAPILARI',
            class_level=2,
            exam_type='Final',
            file_path='test_bil101.pdf',
            is_approved=True,
        )
        db.session.add(note2)
        db.session.commit()
        note2_id = note2.id

    admin_client = app.test_client()
    admin_client.post('/admin/login', data={'password': 'test-guclu-sifre-99'})
    assert admin_client.get('/download/1').status_code == 200
    admin_client.post(f'/admin/notes/{uploaded_id}/delete')

    with app.app_context():
        u = User.query.filter_by(username='yeni_uye').first()
        assert u.download_credits == 0
        assert u.first_upload_bonus_granted is False
    # Daha önce 1 hak harcanıp açılmış Not #1 ücretsiz kalırken, açılmamış Not #2 için 403 dönmeli
    assert client.get('/preview/1').status_code == 200
    assert client.get(f'/preview/{note2_id}').status_code == 403


def test_credit_economy_first_upload_approval_review_and_redownload(client):
    """Onaylanan her not +5 hak, ilk 5 farklı not değerlendirmesi +1'er hak kazandırmalıdır."""
    # Başka bir kullanıcıya ait onaylı ek notlar oluştur
    with app.app_context():
        extra_ids = []
        for idx in range(6):
            n = Note(
                title=f'Değerlendirme Notu {idx + 1}',
                university='Selçuk Üniversitesi',
                faculty='Teknoloji Fakültesi',
                department='Bilgisayar Mühendisliği',
                course_code=f'BIL90{idx}',
                course_name=f'DERS {idx + 1}',
                class_level=2,
                exam_type='Final',
                file_path='test_bil101.pdf',
                file_type='pdf',
                file_size=400,
                is_approved=True,
            )
            db.session.add(n)
            db.session.flush()
            extra_ids.append(n.id)
        db.session.commit()

    _register_user(client, username='kredi_test')

    # 0 hak ile başlıyor -> ilk 5 farklı nota >=10 karakter yorum yazınca 5 hak kazanmalı
    for i in range(5):
        res = client.post(f'/api/notes/{extra_ids[i]}/comment', json={
            'content': f'Çok faydalı bir ders notu olmuş, özellikle {i + 1}. bölüm harika!'
        })
        assert res.status_code == 200
        assert res.get_json()['review_bonus_granted'] is True

    # 6. farklı notta veya aynı notta tekrar yorumda kredi verilmemeli
    res_6th = client.post(f'/api/notes/{extra_ids[5]}/comment', json={
        'content': 'Bu 6. değerlendirme ama hak sınırı 5 olduğu için kredi vermemeli.'
    })
    assert res_6th.status_code == 200
    assert res_6th.get_json()['review_bonus_granted'] is False

    res_dup = client.post(f'/api/notes/{extra_ids[0]}/comment', json={
        'content': 'Aynı nota ikinci yorum da kredi vermemeli.'
    })
    assert res_dup.status_code == 200
    assert res_dup.get_json()['review_bonus_granted'] is False

    with app.app_context():
        u = User.query.filter_by(username='kredi_test').first()
        assert u.download_credits == 5
        assert u.review_credit_count == 5

    # İlk notu yükle -> geçici +5 (toplam 10) -> onaylanınca kalıcı kalır (hala 10)
    pdf1 = _make_valid_pdf_bytes(pages=1)
    up1 = client.post('/api/upload', data={
        'title': 'Birinci Notum',
        'university': 'Selçuk Üniversitesi',
        'faculty': 'Teknoloji Fakültesi',
        'department': 'Bilgisayar Mühendisliği',
        'course_code': '3301151',
        'course_name': 'MATEMATİK-1',
        'class_level': '1',
        'exam_type': 'Vize',
        'files': (io.BytesIO(pdf1), 'not1.pdf')
    }, content_type='multipart/form-data').get_json()
    nid1 = up1['note_id']
    assert up1['credits'] == 10

    admin_c = app.test_client()
    admin_c.post('/admin/login', data={'password': 'test-guclu-sifre-99'})
    admin_c.post(f'/admin/notes/{nid1}/approve')
    # Çift onay kredi eklememeli
    admin_c.post(f'/admin/notes/{nid1}/approve')

    with app.app_context():
        u = User.query.filter_by(username='kredi_test').first()
        assert u.download_credits == 10

    # 2. notu yükle (henüz kredi yok) -> admin onaylayınca +5 (toplam 15)
    pdf2 = _make_valid_pdf_bytes(pages=2)
    up2 = client.post('/api/upload', data={
        'title': 'İkinci Notum',
        'university': 'Selçuk Üniversitesi',
        'faculty': 'Teknoloji Fakültesi',
        'department': 'Bilgisayar Mühendisliği',
        'course_code': '3301152',
        'course_name': 'FİZİK-1',
        'class_level': '1',
        'exam_type': 'Final',
        'files': (io.BytesIO(pdf2), 'not2.pdf')
    }, content_type='multipart/form-data').get_json()
    nid2 = up2['note_id']
    assert up2['credits'] == 10

    admin_c.post(f'/admin/notes/{nid2}/approve')
    with app.app_context():
        u = User.query.filter_by(username='kredi_test').first()
        assert u.download_credits == 15


def test_teknoloji_fakultesi_all_5_departments_and_course_suggestion_pool(client):
    """Teknoloji Fakültesi'nin 5 bölümü de Bologna derslerine sahip olmalı ve ders öneri havuzu çalışmalıdır."""
    mct_res = client.get('/api/courses?university=Selçuk Üniversitesi&faculty=Teknoloji Fakültesi&department=Mekatronik Mühendisliği')
    assert mct_res.status_code == 200
    mct_json = mct_res.get_json()
    assert mct_json['count'] >= 30
    assert any(c['code'] == '3305502' for c in mct_json['courses'])

    mm_res = client.get('/api/courses?university=Selçuk Üniversitesi&faculty=Teknoloji Fakültesi&department=Metalurji ve Malzeme Mühendisliği')
    assert mm_res.status_code == 200
    mm_json = mm_res.get_json()
    assert mm_json['count'] >= 30
    assert any(c['code'] == '3304501' for c in mm_json['courses'])

    # Öğrenci Hukuk Fakültesi için yeni ders önersin
    _register_user(client, username='hukuk_ogrencisi', faculty='Hukuk Fakültesi', department='Hukuk')
    sug_res = client.post('/api/courses/suggest', json={
        'university': 'Selçuk Üniversitesi',
        'faculty': 'Hukuk Fakültesi',
        'department': 'Hukuk',
        'code': 'HUK205',
        'name': 'BORÇLAR HUKUKU GENEL HÜKÜMLER',
        'class_level': '2',
    })
    assert sug_res.status_code == 201
    assert sug_res.get_json()['approved'] is False
    cid = sug_res.get_json()['course']['id']

    # Onaylanmadan /api/courses içinde görünmemeli
    before_res = client.get('/api/courses?university=Selçuk Üniversitesi&faculty=Hukuk Fakültesi&department=Hukuk').get_json()
    assert not any(c['code'] == 'HUK205' for c in before_res['courses'])

    # Admin onaylayınca /api/courses içinde görünmeli
    admin_c = app.test_client()
    admin_c.post('/admin/login', data={'password': 'test-guclu-sifre-99'})
    admin_c.post(f'/admin/courses/{cid}/approve')

    after_res = client.get('/api/courses?university=Selçuk Üniversitesi&faculty=Hukuk Fakültesi&department=Hukuk').get_json()
    assert any(c['code'] == 'HUK205' for c in after_res['courses'])

    # Ayrıca yeni ders kodlu bir not onaylandığında ders otomatik Course havuzuna eklenmeli
    pdf_bytes = _make_valid_pdf_bytes(pages=1)
    up = client.post('/api/upload', data={
        'title': 'Ceza Hukuku Özeti',
        'university': 'Selçuk Üniversitesi',
        'faculty': 'Hukuk Fakültesi',
        'department': 'Hukuk',
        'course_code': 'HUK301',
        'course_name': 'CEZA HUKUKU ÖZEL HÜKÜMLER',
        'class_level': '3',
        'exam_type': 'Vize',
        'files': (io.BytesIO(pdf_bytes), 'ceza.pdf')
    }, content_type='multipart/form-data').get_json()
    admin_c.post(f"/admin/notes/{up['note_id']}/approve")

    auto_res = client.get('/api/courses?university=Selçuk Üniversitesi&faculty=Hukuk Fakültesi&department=Hukuk').get_json()
    assert any(c['code'] == 'HUK301' for c in auto_res['courses'])


def test_leaderboard_and_badges(client):
    """Liderlik tablosu ve profil rozetleri katkı verilerine göre çalışmalıdır."""
    _register_user(client, username='lider_ogrenci', first_name='Emre', last_name='Yıldız')
    pdf_bytes = _make_valid_pdf_bytes(pages=1)
    up = client.post('/api/upload', data={
        'title': 'Liderlik Test Notu',
        'university': 'Selçuk Üniversitesi',
        'faculty': 'Teknoloji Fakültesi',
        'department': 'Bilgisayar Mühendisliği',
        'course_code': '3301151',
        'course_name': 'MATEMATİK-1',
        'class_level': '1',
        'exam_type': 'Vize',
        'files': (io.BytesIO(pdf_bytes), 'lider.pdf')
    }, content_type='multipart/form-data').get_json()

    admin_c = app.test_client()
    admin_c.post('/admin/login', data={'password': 'test-guclu-sifre-99'})
    admin_c.post(f"/admin/notes/{up['note_id']}/approve")

    prof = client.get('/profil')
    assert prof.status_code == 200
    assert 'İlk Paylaşım'.encode('utf-8') in prof.data
    assert 'Onaylı Paylaşımcı'.encode('utf-8') in prof.data

    lb = client.get('/liderlik')
    assert lb.status_code == 200
    assert 'Emre Yıldız'.encode('utf-8') in lb.data
    assert 'Teknoloji Fakültesi'.encode('utf-8') in lb.data
    assert 'Selçuk Üniversitesi'.encode('utf-8') in lb.data


def test_sub_moderator_role_assignment_and_scope_enforcement(client):
    """Süper admin alt moderatör atayabilmeli; moderatör yalnızca kendi kapsamını yönetebilmelidir."""
    # İki farklı fakülteye ait bekleyen notlar oluştur
    with app.app_context():
        n_law = Note(
            title='Hukuk Bekleyen Not',
            university='Selçuk Üniversitesi',
            faculty='Hukuk Fakültesi',
            department='Hukuk',
            course_code='HUK110',
            course_name='ROMA HUKUKU',
            class_level=1,
            exam_type='Vize',
            file_path='test_bil101.pdf',
            is_approved=False,
        )
        n_tech = Note(
            title='Teknoloji Bekleyen Not',
            university='Selçuk Üniversitesi',
            faculty='Teknoloji Fakültesi',
            department='Bilgisayar Mühendisliği',
            course_code='3301151',
            course_name='MATEMATİK-1',
            class_level=1,
            exam_type='Vize',
            file_path='test_bil101.pdf',
            is_approved=False,
        )
        db.session.add(n_law)
        db.session.add(n_tech)
        db.session.commit()
        law_id = n_law.id
        tech_id = n_tech.id

    _register_user(client, username='hukuk_mod', faculty='Hukuk Fakültesi', department='Hukuk')
    with app.app_context():
        mod_user_id = User.query.filter_by(username='hukuk_mod').first().id

    # Moderatör olmadan /admin erişimi reddedilmeli
    assert client.get('/admin', follow_redirects=False).status_code == 302

    # Süper admin tarafından Hukuk Fakültesi moderatörü olarak ata
    admin_c = app.test_client()
    admin_c.post('/admin/login', data={'password': 'test-guclu-sifre-99'})
    role_res = admin_c.post(f'/admin/users/{mod_user_id}/role', data={
        'role': 'moderator',
        'mod_university': 'Selçuk Üniversitesi',
        'mod_faculty': 'Hukuk Fakültesi',
        'mod_department': '',
    }, follow_redirects=False)
    assert role_res.status_code == 302

    # Alt moderatör /admin görebilir ama yalnızca Hukuk Fakültesi notunu görür
    mod_dash = client.get('/admin')
    assert mod_dash.status_code == 200
    assert 'Hukuk Bekleyen Not'.encode('utf-8') in mod_dash.data
    assert 'Teknoloji Bekleyen Not'.encode('utf-8') not in mod_dash.data

    # Kendi fakültesindeki notu onaylayabilir
    assert client.post(f'/admin/notes/{law_id}/approve', follow_redirects=False).status_code == 302
    with app.app_context():
        assert db.session.get(Note, law_id).is_approved is True

    # Başka fakültedeki notu onaylayamaz (403)
    assert client.post(f'/admin/notes/{tech_id}/approve').status_code == 403

    # Süper admin yetkili rol/üniversite rotalarına erişemez
    assert client.post(f'/admin/users/{mod_user_id}/role', data={'role': 'student'}, follow_redirects=False).status_code == 302
    assert client.post('/admin/universities/add', data={'name': 'Yetkisiz Üni'}, follow_redirects=False).status_code == 302
    with app.app_context():
        assert University.query.filter_by(name='Yetkisiz Üni').first() is None

    # Süper admin yetkiyi geri alınca moderatörün erişimi kapanır
    admin_c.post(f'/admin/users/{mod_user_id}/role', data={'role': 'student'})
    assert client.get('/admin', follow_redirects=False).status_code == 302


def test_bookmarks_exam_schedule_and_notifications(client):
    """Favorileme, sınav takvimi ekleme ve eşleşen ders notu onayında otomatik bildirim testleri."""
    _register_user(client, username='takvim_ogrenci')

    # 1. Notu favorilere ekle -> profilde görünmeli -> tekrar tıklayınca çıkmalı
    bm1 = client.post('/api/bookmarks/1')
    assert bm1.status_code == 200
    assert bm1.get_json()['bookmarked'] is True
    assert 'İşletim Sistemleri Temel Notları'.encode('utf-8') in client.get('/profil').data

    bm2 = client.post('/api/bookmarks/1')
    assert bm2.status_code == 200
    assert bm2.get_json()['bookmarked'] is False

    # 2. Sınav takvimine gelecek tarihli bir ders ekle
    from datetime import date, timedelta
    future_date = (date.today() + timedelta(days=7)).strftime('%Y-%m-%d')
    cal_res = client.post('/takvim/ekle', data={
        'course_code': '3301501',
        'course_name': 'YAZILIM MÜHENDİSLİĞİ',
        'exam_type': 'Vize',
        'exam_date': future_date,
        'notes': '1-6. haftalar',
    }, follow_redirects=True)
    assert cal_res.status_code == 200
    assert 'YAZILIM MÜHENDİSLİĞİ'.encode('utf-8') in cal_res.data
    assert '7 gün kaldı'.encode('utf-8') in cal_res.data

    # 3. Başka biri bu ders için not yükleyip admin onaylayınca sınav sahibine otomatik bildirim gitmeli
    other_c = app.test_client()
    _register_user(other_c, username='not_paylasan')
    pdf_bytes = _make_valid_pdf_bytes(pages=1)
    up = other_c.post('/api/upload', data={
        'title': 'Yazılım Mühendisliği Vize Özeti',
        'university': 'Selçuk Üniversitesi',
        'faculty': 'Teknoloji Fakültesi',
        'department': 'Bilgisayar Mühendisliği',
        'course_code': '3301501',
        'course_name': 'YAZILIM MÜHENDİSLİĞİ',
        'class_level': '3',
        'exam_type': 'Vize',
        'files': (io.BytesIO(pdf_bytes), 'ym.pdf')
    }, content_type='multipart/form-data').get_json()

    admin_c = app.test_client()
    admin_c.post('/admin/login', data={'password': 'test-guclu-sifre-99'})
    admin_c.post(f"/admin/notes/{up['note_id']}/approve")

    cal_after = client.get('/takvim')
    assert cal_after.status_code == 200
    assert 'Sınav Dersinize Yeni Not'.encode('utf-8') in cal_after.data
    assert 'Yazılım Mühendisliği Vize Özeti'.encode('utf-8') in cal_after.data

    # Tüm bildirimleri okundu işaretle
    read_res = client.post('/api/notifications/read-all', json={})
    assert read_res.status_code == 200
    with app.app_context():
        u = User.query.filter_by(username='takvim_ogrenci').first()
        assert Notification.query.filter_by(user_id=u.id, is_read=False).count() == 0


def test_cross_faculty_upload_does_not_hijack_teknoloji_bologna_code(client):
    """Başka fakültelerde manuel girilen dersler Teknoloji Fakültesi Bologna kodunu almamalıdır."""
    _register_user(client, username='fen_ogrencisi', faculty='Fen Fakültesi', department='Fizik')
    pdf1 = _make_valid_pdf_bytes(pages=1)
    res_fen = client.post('/api/upload', data={
        'title': 'Fen Fizik 1 Notu',
        'university': 'Selçuk Üniversitesi',
        'faculty': 'Fen Fakültesi',
        'department': 'Fizik',
        'course_code': '',
        'course_name': 'FİZİK-1',
        'class_level': '1',
        'exam_type': 'Vize',
        'files': (io.BytesIO(pdf1), 'fen_fizik.pdf')
    }, content_type='multipart/form-data')
    assert res_fen.status_code == 201
    fen_nid = res_fen.get_json()['note_id']
    with app.app_context():
        fen_note = db.session.get(Note, fen_nid)
        assert fen_note.course_code == 'GENEL'

    # Teknoloji Fakültesi Makine Mühendisliği ise kendi Matematik-1 kodunu (3303120) almalı (Bilgisayar'ın 3301151'ini değil)
    pdf2 = _make_valid_pdf_bytes(pages=3)
    res_me = client.post('/api/upload', data={
        'title': 'Makine Mat 1 Notu',
        'university': 'Selçuk Üniversitesi',
        'faculty': 'Teknoloji Fakültesi',
        'department': 'Makine Mühendisliği',
        'course_code': '',
        'course_name': 'MATEMATİK-1',
        'class_level': '1',
        'exam_type': 'Vize',
        'files': (io.BytesIO(pdf2), 'makine_mat.pdf')
    }, content_type='multipart/form-data')
    assert res_me.status_code == 201
    me_nid = res_me.get_json()['note_id']
    with app.app_context():
        me_note = db.session.get(Note, me_nid)
        assert me_note.course_code == '3303120'


def test_genel_course_code_related_notes_isolated_by_course_and_department(client):
    """'GENEL' ders kodlu notlar detay sayfasında farklı bölüm veya ders adlarıyla karışmamalıdır."""
    with app.app_context():
        n_tip1 = Note(
            title='Tıp Anatomi Vize 1',
            university='Selçuk Üniversitesi',
            faculty='Tıp Fakültesi',
            department='Tıp',
            course_code='GENEL',
            course_name='ANATOMİ',
            class_level=1,
            exam_type='Vize',
            file_path='test_bil101.pdf',
            is_approved=True,
        )
        n_tip2 = Note(
            title='Tıp Anatomi Final 2',
            university='Selçuk Üniversitesi',
            faculty='Tıp Fakültesi',
            department='Tıp',
            course_code='GENEL',
            course_name='ANATOMİ',
            class_level=1,
            exam_type='Final',
            file_path='test_bil101.pdf',
            is_approved=True,
        )
        n_huk = Note(
            title='Hukuk Anayasa Özeti',
            university='Selçuk Üniversitesi',
            faculty='Hukuk Fakültesi',
            department='Hukuk',
            course_code='GENEL',
            course_name='ANAYASA HUKUKU',
            class_level=1,
            exam_type='Vize',
            file_path='test_bil101.pdf',
            is_approved=True,
        )
        db.session.add_all([n_tip1, n_tip2, n_huk])
        db.session.commit()
        tip1_id = n_tip1.id

    res = client.get(f'/not/{tip1_id}')
    assert res.status_code == 200
    assert 'Tıp Anatomi Final 2'.encode('utf-8') in res.data
    assert 'Hukuk Anayasa Özeti'.encode('utf-8') not in res.data


def test_stats_page_includes_5th_and_6th_year_and_distinct_genel_courses(client):
    """İstatistikler sayfasında 5. ve 6. sınıf verileri yer almalı ve farklı GENEL dersler ayrı sayılmalıdır."""
    import json
    with app.app_context():
        n5 = Note(
            title='5. Sınıf Klinik Notu',
            university='Selçuk Üniversitesi',
            faculty='Tıp Fakültesi',
            department='Tıp',
            course_code='GENEL',
            course_name='DAHİLİYE',
            class_level=5,
            exam_type='Final',
            file_path='test_bil101.pdf',
            is_approved=True,
        )
        n6 = Note(
            title='6. Sınıf İntörn Notu',
            university='Selçuk Üniversitesi',
            faculty='Tıp Fakültesi',
            department='Tıp',
            course_code='GENEL',
            course_name='ACİL TIP',
            class_level=6,
            exam_type='Genel',
            file_path='test_bil101.pdf',
            is_approved=True,
        )
        db.session.add_all([n5, n6])
        db.session.commit()

    res = client.get('/istatistikler')
    assert res.status_code == 200
    html = res.data.decode('utf-8')
    chunk = html.split('<script id="chartData" type="application/json">', 1)[1].split('</script>', 1)[0]
    chart_json = json.loads(chunk)
    assert len(chart_json['classStats']) == 6
    assert chart_json['classStats'][4] == 1
    assert chart_json['classStats'][5] == 1

    # BIL101 + DAHİLİYE (GENEL) + ACİL TIP (GENEL) = 3 benzersiz ders
    from app import _count_distinct_approved_courses
    with app.app_context():
        assert _count_distinct_approved_courses() == 3


def test_unlocked_note_shows_download_icon_when_credits_reach_zero(client):
    """Kredisi 0 olan kullanıcının kendi yüklediği ve önceden açtığı notlar ana sayfada kilitli görünmemelidir."""
    with app.app_context():
        n2 = Note(
            title='Kilitli Kalacak Not',
            university='Selçuk Üniversitesi',
            faculty='Teknoloji Fakültesi',
            department='Bilgisayar Mühendisliği',
            course_code='BIL299',
            course_name='SİSTEM PROGRAMLAMA',
            class_level=3,
            exam_type='Vize',
            file_path='test_bil101.pdf',
            is_approved=True,
        )
        db.session.add(n2)
        db.session.commit()
        n2_id = n2.id

    _register_user(client, username='kilit_kontrol')
    pdf = _make_valid_pdf_bytes(pages=1)
    up = client.post('/api/upload', data={
        'title': 'Benim Paylaştığım Onaylı Not',
        'university': 'Selçuk Üniversitesi',
        'faculty': 'Teknoloji Fakültesi',
        'department': 'Bilgisayar Mühendisliği',
        'course_code': '3301151',
        'course_name': 'MATEMATİK-1',
        'class_level': '1',
        'exam_type': 'Vize',
        'files': (io.BytesIO(pdf), 'benim.pdf')
    }, content_type='multipart/form-data').get_json()
    own_id = up['note_id']

    admin_c = app.test_client()
    admin_c.post('/admin/login', data={'password': 'test-guclu-sifre-99'})
    admin_c.post(f'/admin/notes/{own_id}/approve')

    # Not #1'i indirerek kilidini aç, ardından kalan 4 krediyi sıfırla
    assert client.get('/download/1').status_code == 200
    with app.app_context():
        u = User.query.filter_by(username='kilit_kontrol').first()
        u.download_credits = 0
        db.session.commit()

    home = client.get('/?view=list').data.decode('utf-8')
    # Not #1 (açılmış) ve own_id (kendi notu) -> fa-download; n2_id -> fa-lock
    assert f'/download/1' in home
    part_1 = home.split('href="/download/1"', 1)[1].split('</a>', 1)[0]
    part_own = home.split(f'href="/download/{own_id}"', 1)[1].split('</a>', 1)[0]
    part_2 = home.split(f'href="/download/{n2_id}"', 1)[1].split('</a>', 1)[0]
    assert 'fa-download' in part_1
    assert 'fa-download' in part_own
    assert 'fa-lock' in part_2


def test_init_db_reset_seeds_academic_catalog(client):
    """init_database(reset=True) veritabanını sıfırladıktan sonra akademik kataloğu yeniden yüklemelidir."""
    from init_db import init_database
    with app.app_context():
        init_database(reset=True)
        assert University.query.filter_by(name='Selçuk Üniversitesi').first() is not None
        assert Faculty.query.count() == 24
        assert Department.query.count() >= 100


def test_moderator_dashboard_with_partial_scope_and_comment_moderation(client):
    """mod_department=None olan alt moderatör paneli açabilmeli ve kendi kapsamındaki yorumları silebilmelidir."""
    with app.app_context():
        c = Comment(note_id=1, author_name='Öğrenci X', content='Deneme yorum içeriği')
        db.session.add(c)
        db.session.commit()
        cid = c.id

    _register_user(client, username='tek_mod', faculty='Teknoloji Fakültesi', department='Bilgisayar Mühendisliği')
    with app.app_context():
        uid = User.query.filter_by(username='tek_mod').first().id

    admin_c = app.test_client()
    admin_c.post('/admin/login', data={'password': 'test-guclu-sifre-99'})
    admin_c.post(f'/admin/users/{uid}/role', data={
        'role': 'moderator',
        'mod_university': 'Selçuk Üniversitesi',
        'mod_faculty': 'Teknoloji Fakültesi',
        'mod_department': '',
    })

    mod_dash = client.get('/admin')
    assert mod_dash.status_code == 200
    assert 'Deneme yorum içeriği'.encode('utf-8') in mod_dash.data

    detail_res = client.get('/not/1')
    assert detail_res.status_code == 200
    assert f'/admin/comments/{cid}/delete'.encode('utf-8') in detail_res.data


def test_admin_can_view_and_edit_user_credits(client):
    """Süper yönetici /admin#tab-users üzerinden üye kredilerini görüntüleyip düzenleyebilmelidir."""
    _register_user(client, username='arkadas1', first_name='Kaan', last_name='Demir')
    with app.app_context():
        u = User.query.filter_by(username='arkadas1').first()
        uid = u.id
        assert u.download_credits == 0

    # Normal öğrenci veya moderatör kredi değiştirememeli
    unauth_res = client.post(f'/admin/users/{uid}/credits', data={'mode': 'set', 'credits': '50'}, follow_redirects=False)
    assert unauth_res.status_code == 302
    assert '/admin/login' in unauth_res.headers['Location']
    with app.app_context():
        assert db.session.get(User, uid).download_credits == 0

    # Süper admin girişi -> panelde üye kredisi ve düzenleme formu görünmeli
    admin_c = app.test_client()
    admin_c.post('/admin/login', data={'password': 'test-guclu-sifre-99'})
    dash = admin_c.get('/admin')
    assert dash.status_code == 200
    assert f'/admin/users/{uid}/credits'.encode('utf-8') in dash.data
    assert b'@arkadas1' in dash.data

    # 1. Tek tıkla +5 kredi ekle
    add_res = admin_c.post(f'/admin/users/{uid}/credits', data={'mode': 'add', 'delta': '5'}, follow_redirects=False)
    assert add_res.status_code == 302
    assert '#tab-users' in add_res.headers['Location']
    with app.app_context():
        u = db.session.get(User, uid)
        assert u.download_credits == 5
        assert CreditTransaction.query.filter_by(user_id=uid, delta=5).count() == 1
        assert Notification.query.filter_by(user_id=uid).count() == 1

    # Arkadaş artık not indirebilmeli
    assert client.get('/download/1').status_code == 200

    # 2. Yönetici doğrudan bakiyeyi 25'e ayarlayabilmeli
    set_res = admin_c.post(f'/admin/users/{uid}/credits', data={'mode': 'set', 'credits': '25'}, follow_redirects=False)
    assert set_res.status_code == 302
    with app.app_context():
        u = db.session.get(User, uid)
        assert u.download_credits == 25
