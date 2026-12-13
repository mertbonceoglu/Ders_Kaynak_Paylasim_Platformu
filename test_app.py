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
from models import Note, NoteFile, Comment, NoteReport, NoteRequest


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
        pdf_bytes = _make_valid_pdf_bytes(pages=2)
        sample_file = os.path.join(app.config['UPLOAD_FOLDER'], 'test_bil101.pdf')
        with open(sample_file, 'wb') as f:
            f.write(pdf_bytes)

        note = Note(
            title="İşletim Sistemleri Temel Notları",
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

    response = client.post('/api/upload', data=data, content_type='multipart/form-data')
    assert response.status_code == 201
    json_data = response.get_json()
    assert json_data['success'] is True
    assert json_data['page_count'] == 3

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
    pdf1 = _make_valid_pdf_bytes(pages=2)
    pdf2 = _make_valid_pdf_bytes(pages=3)
    pdf3 = _make_valid_pdf_bytes(pages=1)

    res = client.post('/api/upload', data={
        'title': 'Hafta 1-3 Slayt Paketi',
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

    # Anonim kullanıcı indiremez ve önizleyemez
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
    pdf_content = _make_valid_pdf_bytes(pages=1)
    up_res = client.post('/api/upload', data={
        'title': 'Yanlış Başlık',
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
    # 1. Not isteği oluştur
    req_res = client.post('/api/requests', json={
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
        assert dl.status_code == 200
        disp = dl.headers.get('Content-Disposition', '')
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
