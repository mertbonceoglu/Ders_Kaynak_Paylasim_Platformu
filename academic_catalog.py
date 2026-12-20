"""
Üniversite, Fakülte ve Bölüm Akademik Kataloğu
Selçuk Üniversitesi'nin tüm 24 fakültesini ve tüm bölümlerini varsayılan olarak yükler;
yönetici panelinden eklenen diğer üniversitelerle birlikte ağaç yapısını sunar.
"""

from sqlalchemy.orm import selectinload

from models import db, University, Faculty, Department
from bologna_courses import tr_fold

DEFAULT_UNIVERSITIES = [
    {
        "name": "Selçuk Üniversitesi",
        "city": "Konya",
        "short_name": "SÜ",
        "faculties": [
            {
                "name": "Akşehir İktisadi ve İdari Bilimler Fakültesi",
                "departments": [
                    {"name": "İşletme"},
                    {"name": "Maliye"},
                ],
            },
            {
                "name": "Akşehir Mühendislik ve Mimarlık Fakültesi",
                "departments": [
                    {"name": "Gıda Mühendisliği"},
                    {"name": "Makine Mühendisliği"},
                ],
            },
            {
                "name": "Beyşehir Ali Akkanat İşletme Fakültesi",
                "departments": [
                    {"name": "İşletme"},
                    {"name": "Uluslararası Ticaret ve İşletmecilik"},
                    {"name": "Yönetim Bilişim Sistemleri"},
                ],
            },
            {
                "name": "Beyşehir Ali Akkanat Turizm Fakültesi",
                "departments": [
                    {"name": "Gastronomi ve Mutfak Sanatları"},
                    {"name": "Turizm İşletmeciliği"},
                    {"name": "Turizm Rehberliği"},
                ],
            },
            {
                "name": "Eczacılık Fakültesi",
                "departments": [
                    {"name": "Eczacılık"},
                ],
            },
            {
                "name": "Edebiyat Fakültesi",
                "departments": [
                    {"name": "Alman Dili ve Edebiyatı"},
                    {"name": "Arap Dili ve Edebiyatı"},
                    {"name": "Arapça Mütercim ve Tercümanlık"},
                    {"name": "Arkeoloji"},
                    {"name": "Fars Dili ve Edebiyatı"},
                    {"name": "Felsefe"},
                    {"name": "Fransız Dili ve Edebiyatı"},
                    {"name": "İngiliz Dili ve Edebiyatı"},
                    {"name": "İngilizce Mütercim ve Tercümanlık"},
                    {"name": "Karşılaştırmalı Edebiyat"},
                    {"name": "Psikoloji"},
                    {"name": "Rus Dili ve Edebiyatı"},
                    {"name": "Sanat Tarihi"},
                    {"name": "Sosyoloji"},
                    {"name": "Tarih"},
                    {"name": "Türk Dili ve Edebiyatı"},
                    {"name": "Urdu Dili ve Edebiyatı"},
                ],
            },
            {
                "name": "Eğitim Fakültesi",
                "departments": [
                    {"name": "İlköğretim Matematik Öğretmenliği"},
                    {"name": "Okul Öncesi Öğretmenliği"},
                    {"name": "Özel Eğitim Öğretmenliği"},
                    {"name": "Rehberlik ve Psikolojik Danışmanlık"},
                    {"name": "Sınıf Öğretmenliği"},
                    {"name": "Türkçe Öğretmenliği"},
                ],
            },
            {
                "name": "Fen Fakültesi",
                "departments": [
                    {"name": "Aktüerya Bilimleri"},
                    {"name": "Biyokimya"},
                    {"name": "Biyoloji"},
                    {"name": "Biyoteknoloji"},
                    {"name": "Fizik"},
                    {"name": "İstatistik"},
                    {"name": "Kimya"},
                    {"name": "Matematik"},
                ],
            },
            {
                "name": "Güzel Sanatlar Fakültesi",
                "departments": [
                    {"name": "Çizgi Film ve Animasyon"},
                    {"name": "Endüstriyel Tasarım"},
                    {"name": "Geleneksel Türk Sanatları"},
                    {"name": "Grafik"},
                    {"name": "Heykel"},
                    {"name": "Resim"},
                    {"name": "Seramik"},
                ],
            },
            {
                "name": "Hemşirelik Fakültesi",
                "departments": [
                    {"name": "Hemşirelik"},
                ],
            },
            {
                "name": "Hukuk Fakültesi",
                "departments": [
                    {"name": "Hukuk"},
                ],
            },
            {
                "name": "İktisadi ve İdari Bilimler Fakültesi",
                "departments": [
                    {"name": "İktisat"},
                    {"name": "İşletme"},
                    {"name": "Siyaset Bilimi ve Kamu Yönetimi"},
                    {"name": "Uluslararası İlişkiler"},
                    {"name": "Uluslararası Ticaret ve Finansman"},
                ],
            },
            {
                "name": "İlahiyat Fakültesi",
                "departments": [
                    {"name": "Felsefe ve Din Bilimleri"},
                    {"name": "İlahiyat"},
                    {"name": "İslam Tarihi ve Sanatları"},
                    {"name": "Temel İslam Bilimleri"},
                ],
            },
            {
                "name": "İletişim Fakültesi",
                "departments": [
                    {"name": "Gazetecilik"},
                    {"name": "Halkla İlişkiler ve Tanıtım"},
                    {"name": "Radyo, Televizyon ve Sinema"},
                    {"name": "Reklamcılık"},
                ],
            },
            {
                "name": "Kulu Sağlık Bilimleri Fakültesi",
                "departments": [
                    {"name": "Beslenme ve Diyetetik"},
                    {"name": "Fizyoterapi ve Rehabilitasyon"},
                    {"name": "Hemşirelik"},
                ],
            },
            {
                "name": "Mimarlık ve Tasarım Fakültesi",
                "departments": [
                    {"name": "Ayakkabı Tasarımı ve Üretimi"},
                    {"name": "El Sanatları"},
                    {"name": "İç Mimarlık"},
                    {"name": "Mimarlık"},
                    {"name": "Moda Tasarımı"},
                    {"name": "Peyzaj Mimarlığı"},
                ],
            },
            {
                "name": "Nezahat Keleşoğlu Diş Hekimliği Fakültesi",
                "departments": [
                    {"name": "Diş Hekimliği"},
                ],
            },
            {
                "name": "Sağlık Bilimleri Fakültesi",
                "departments": [
                    {"name": "Acil Yardım ve Afet Yönetimi"},
                    {"name": "Beslenme ve Diyetetik"},
                    {"name": "Çocuk Gelişimi"},
                    {"name": "Ebelik"},
                    {"name": "Fizyoterapi ve Rehabilitasyon"},
                    {"name": "Odyoloji"},
                    {"name": "Sağlık Yönetimi"},
                    {"name": "Sosyal Hizmet"},
                ],
            },
            {
                "name": "Spor Bilimleri Fakültesi",
                "departments": [
                    {"name": "Antrenörlük Eğitimi"},
                    {"name": "Beden Eğitimi ve Spor Öğretmenliği"},
                    {"name": "Rekreasyon"},
                    {"name": "Spor Yöneticiliği"},
                ],
            },
            {
                "name": "Teknoloji Fakültesi",
                "departments": [
                    {"name": "Bilgisayar Mühendisliği", "bologna_key": "ceng"},
                    {"name": "Elektrik-Elektronik Mühendisliği", "bologna_key": "ee"},
                    {"name": "Makine Mühendisliği", "bologna_key": "me"},
                    {"name": "Mekatronik Mühendisliği", "bologna_key": "mct"},
                    {"name": "Metalurji ve Malzeme Mühendisliği", "bologna_key": "mm"},
                ],
            },
            {
                "name": "Tıp Fakültesi",
                "departments": [
                    {"name": "Tıp"},
                ],
            },
            {
                "name": "Turizm Fakültesi",
                "departments": [
                    {"name": "Gastronomi ve Mutfak Sanatları"},
                    {"name": "Rekreasyon Yönetimi"},
                    {"name": "Turizm İşletmeciliği"},
                    {"name": "Turizm Rehberliği"},
                ],
            },
            {
                "name": "Veteriner Fakültesi",
                "departments": [
                    {"name": "Veteriner Hekimliği"},
                ],
            },
            {
                "name": "Ziraat Fakültesi",
                "departments": [
                    {"name": "Bahçe Bitkileri"},
                    {"name": "Bitki Koruma"},
                    {"name": "Gıda Mühendisliği"},
                    {"name": "Tarım Ekonomisi"},
                    {"name": "Tarım Makineleri ve Teknolojileri Mühendisliği"},
                    {"name": "Tarımsal Yapılar ve Sulama"},
                    {"name": "Tarla Bitkileri"},
                    {"name": "Toprak Bilimi ve Bitki Besleme"},
                    {"name": "Zootekni"},
                ],
            },
        ],
    }
]


def seed_academic_catalog() -> dict[str, int]:
    """
    Selçuk Üniversitesi'nin tüm fakültelerini ve bölümlerini veritabanına idempotent biçimde ekler.
    Mevcut kayıtlara zarar vermez; eksik fakülte/bölümleri ve bologna_key bilgisini tamamlar.
    """
    added_unis = 0
    added_facs = 0
    added_depts = 0

    for uni_data in DEFAULT_UNIVERSITIES:
        uni = University.query.filter_by(name=uni_data["name"]).first()
        if not uni:
            uni = University(
                name=uni_data["name"],
                city=uni_data.get("city"),
                short_name=uni_data.get("short_name"),
            )
            db.session.add(uni)
            db.session.flush()
            added_unis += 1

        existing_facs = {f.name: f for f in Faculty.query.filter_by(university_id=uni.id).all()}
        for fac_data in uni_data.get("faculties", []):
            fac = existing_facs.get(fac_data["name"])
            if not fac:
                fac = Faculty(university_id=uni.id, name=fac_data["name"])
                db.session.add(fac)
                db.session.flush()
                existing_facs[fac.name] = fac
                added_facs += 1

            existing_depts = {d.name: d for d in Department.query.filter_by(faculty_id=fac.id).all()}
            for dept_data in fac_data.get("departments", []):
                dept_name = dept_data["name"]
                b_key = dept_data.get("bologna_key")
                dept = existing_depts.get(dept_name)
                if not dept:
                    dept = Department(faculty_id=fac.id, name=dept_name, bologna_key=b_key)
                    db.session.add(dept)
                    existing_depts[dept_name] = dept
                    added_depts += 1
                elif b_key and not dept.bologna_key:
                    dept.bologna_key = b_key

    db.session.commit()
    return {
        "universities": added_unis,
        "faculties": added_facs,
        "departments": added_depts,
    }


def get_academic_catalog_tree() -> list[dict]:
    """Tüm üniversite -> fakülte -> bölüm ağacını JSON uyumlu sıralı liste olarak döndürür."""
    universities = (
        University.query
        .options(selectinload(University.faculties).selectinload(Faculty.departments))
        .all()
    )
    universities_sorted = sorted(universities, key=lambda u: tr_fold(u.name))
    tree = []
    for uni in universities_sorted:
        facs_sorted = sorted(uni.faculties, key=lambda f: tr_fold(f.name))
        fac_list = []
        for fac in facs_sorted:
            depts_sorted = sorted(fac.departments, key=lambda d: tr_fold(d.name))
            fac_list.append({
                "id": fac.id,
                "name": fac.name,
                "departments": [
                    {
                        "id": d.id,
                        "name": d.name,
                        "bologna_key": d.bologna_key,
                    }
                    for d in depts_sorted
                ],
            })
        tree.append({
            "id": uni.id,
            "name": uni.name,
            "city": uni.city or "",
            "short_name": uni.short_name or "",
            "faculties": fac_list,
        })
    return tree
