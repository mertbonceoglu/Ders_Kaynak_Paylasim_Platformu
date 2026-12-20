"""
Rozet Sistemi (15 Zorluk Seviyeli Rozet), Rozet Puanı ve Üniversite / Fakülte / Öğrenci Liderlik Tablosu
"""

from sqlalchemy import case, func
from bologna_courses import tr_fold
from models import db, User, Note, Comment, Bookmark, NoteRequest


BADGE_DEFINITIONS = [
    # Başlangıç
    {
        'key': 'first_share',
        'name': 'İlk Paylaşım',
        'icon': 'fa-seedling',
        'color': 'success',
        'difficulty': 'Başlangıç',
        'points': 15,
        'desc': 'İlk ders notunu yükleyerek dayanışmaya katıldı.',
    },
    {
        'key': 'first_reviewer',
        'name': 'İlk Değerlendirme',
        'icon': 'fa-comment-dots',
        'color': 'info',
        'difficulty': 'Başlangıç',
        'points': 15,
        'desc': 'İlk ders notu değerlendirmesini/yorumunu paylaştı.',
    },
    {
        'key': 'approved_contributor',
        'name': 'Onaylı Paylaşımcı',
        'icon': 'fa-circle-check',
        'color': 'primary',
        'difficulty': 'Başlangıç',
        'points': 25,
        'desc': 'En az 1 ders notu moderasyon onayından geçti.',
    },
    # Orta
    {
        'key': 'request_hero',
        'name': 'İstek Kurtarıcı',
        'icon': 'fa-hand-holding-heart',
        'color': 'rose',
        'difficulty': 'Orta',
        'points': 40,
        'desc': "Not İsteği Panosu'ndan en az 1 açık isteği onaylı notla karşıladı.",
    },
    {
        'key': 'active_reviewer',
        'name': 'Aktif Değerlendirici',
        'icon': 'fa-comments',
        'color': 'info',
        'difficulty': 'Orta',
        'points': 45,
        'desc': 'Diğer öğrencilerin notlarına 5+ değerlendirme yaptı.',
    },
    {
        'key': 'multi_course',
        'name': 'Çok Yönlü Öğrenci',
        'icon': 'fa-layer-group',
        'color': 'purple',
        'difficulty': 'Orta',
        'points': 50,
        'desc': 'En az 3 farklı dersten onaylı ders notu paylaştı.',
    },
    {
        'key': 'bookmarked_author',
        'name': 'Başucu Kaynağı',
        'icon': 'fa-bookmark',
        'color': 'warning',
        'difficulty': 'Orta',
        'points': 60,
        'desc': 'Paylaştığı onaylı notlar toplamda 10+ kez kaydedildi.',
    },
    {
        'key': 'helpful_author',
        'name': 'Faydalı Kalem',
        'icon': 'fa-thumbs-up',
        'color': 'teal',
        'difficulty': 'Orta',
        'points': 65,
        'desc': 'Paylaştığı notlar 10+ faydalı oyu topladı.',
    },
    # Zor
    {
        'key': 'knowledge_ambassador',
        'name': 'Bilgi Elçisi',
        'icon': 'fa-award',
        'color': 'warning',
        'difficulty': 'Zor',
        'points': 100,
        'desc': '5 veya daha fazla onaylı ders notu paylaştı.',
    },
    {
        'key': 'popular_source',
        'name': 'Popüler Kaynak',
        'icon': 'fa-fire',
        'color': 'danger',
        'difficulty': 'Zor',
        'points': 110,
        'desc': 'Paylaştığı notlar toplamda 25+ kez indirildi.',
    },
    {
        'key': 'encyclopedia',
        'name': 'Arşiv Mimarı',
        'icon': 'fa-book-open',
        'color': 'purple',
        'difficulty': 'Zor',
        'points': 120,
        'desc': 'Paylaştığı onaylı notlarla toplam 100+ sayfa kaynak üretti.',
    },
    {
        'key': 'community_favorite',
        'name': 'Topluluk Yıldızı',
        'icon': 'fa-star',
        'color': 'warning',
        'difficulty': 'Zor',
        'points': 150,
        'desc': 'Paylaştığı onaylı notlar toplamda 50+ faydalı oyu topladı.',
    },
    # Efsane
    {
        'key': 'archive_legend',
        'name': 'Not Efsanesi',
        'icon': 'fa-crown',
        'color': 'danger',
        'difficulty': 'Efsane',
        'points': 250,
        'desc': '15 veya daha fazla onaylı ders notu paylaşarak arşivin temel taşlarından oldu.',
    },
    {
        'key': 'viral_mentor',
        'name': 'Kampüs Fenomeni',
        'icon': 'fa-bolt',
        'color': 'danger',
        'difficulty': 'Efsane',
        'points': 300,
        'desc': 'Paylaştığı onaylı notlar toplamda 150+ kez indirildi.',
    },
    # Özel
    {
        'key': 'faculty_rep',
        'name': 'Fakülte Temsilcisi',
        'icon': 'fa-shield-halved',
        'color': 'dark',
        'difficulty': 'Özel',
        'points': 150,
        'desc': 'Platformda gönüllü bölüm/fakülte moderatörü olarak görev yapıyor.',
    },
]

MAX_BADGE_SCORE = sum(b['points'] for b in BADGE_DEFINITIONS)


def _course_identity(course_code: str | None, course_name: str | None) -> str:
    code = (course_code or '').strip().upper()
    if code and code != 'GENEL':
        return f"CODE:{code}"
    return f"NAME:{tr_fold(course_name or '')}"


def _build_gamification_dict(
    *,
    is_moderator: bool,
    review_credit_count: int,
    total_uploads: int,
    approved_notes: int,
    total_downloads: int,
    total_upvotes: int,
    comments_count: int,
    total_pages: int = 0,
    distinct_courses: int = 0,
    total_bookmarks_received: int = 0,
    fulfilled_requests: int = 0,
) -> dict:
    """Önceden toplanmış metriklerden kazanılan rozetler, rozet puanı ve ilerleme verilerini üretir."""
    review_progress = max(comments_count, review_credit_count or 0)
    earned_keys = set()
    if total_uploads >= 1:
        earned_keys.add('first_share')
    if review_progress >= 1:
        earned_keys.add('first_reviewer')
    if approved_notes >= 1:
        earned_keys.add('approved_contributor')
    if fulfilled_requests >= 1:
        earned_keys.add('request_hero')
    if review_progress >= 5:
        earned_keys.add('active_reviewer')
    if distinct_courses >= 3:
        earned_keys.add('multi_course')
    if total_bookmarks_received >= 10:
        earned_keys.add('bookmarked_author')
    if total_upvotes >= 10:
        earned_keys.add('helpful_author')
    if approved_notes >= 5:
        earned_keys.add('knowledge_ambassador')
    if total_downloads >= 25:
        earned_keys.add('popular_source')
    if total_pages >= 100:
        earned_keys.add('encyclopedia')
    if total_upvotes >= 50:
        earned_keys.add('community_favorite')
    if approved_notes >= 15:
        earned_keys.add('archive_legend')
    if total_downloads >= 150:
        earned_keys.add('viral_mentor')
    if is_moderator:
        earned_keys.add('faculty_rep')

    progress_specs = {
        'first_share': (min(total_uploads, 1), 1, 'Yüklenen Not'),
        'first_reviewer': (min(review_progress, 1), 1, 'Değerlendirme'),
        'approved_contributor': (min(approved_notes, 1), 1, 'Onaylı Not'),
        'request_hero': (min(fulfilled_requests, 1), 1, 'Karşılanan İstek'),
        'active_reviewer': (min(review_progress, 5), 5, 'Değerlendirme'),
        'multi_course': (min(distinct_courses, 3), 3, 'Farklı Ders'),
        'bookmarked_author': (min(total_bookmarks_received, 10), 10, 'Alınan Kaydetme'),
        'helpful_author': (min(total_upvotes, 10), 10, 'Faydalı Oyu'),
        'knowledge_ambassador': (min(approved_notes, 5), 5, 'Onaylı Not'),
        'popular_source': (min(total_downloads, 25), 25, 'Toplam İndirme'),
        'encyclopedia': (min(total_pages, 100), 100, 'Toplam Sayfa'),
        'community_favorite': (min(total_upvotes, 50), 50, 'Faydalı Oyu'),
        'archive_legend': (min(approved_notes, 15), 15, 'Onaylı Not'),
        'viral_mentor': (min(total_downloads, 150), 150, 'Toplam İndirme'),
        'faculty_rep': (1 if is_moderator else 0, 1, 'Gönüllü Moderatörlük'),
    }

    all_badges = []
    for b in BADGE_DEFINITIONS:
        current, target, progress_label = progress_specs[b['key']]
        percent = int(round((current / target) * 100)) if target > 0 else 0
        all_badges.append({
            **b,
            'earned': b['key'] in earned_keys,
            'current': current,
            'target': target,
            'percent': min(max(percent, 0), 100),
            'progress_label': progress_label,
        })

    badges = [b for b in BADGE_DEFINITIONS if b['key'] in earned_keys]
    badge_score = sum(b['points'] for b in badges)

    return {
        'total_uploads': total_uploads,
        'approved_notes': approved_notes,
        'total_downloads': total_downloads,
        'total_upvotes': total_upvotes,
        'comments_count': comments_count,
        'total_pages': total_pages,
        'distinct_courses': distinct_courses,
        'total_bookmarks_received': total_bookmarks_received,
        'fulfilled_requests': fulfilled_requests,
        'badge_score': badge_score,
        'contribution_score': badge_score,
        'max_badge_score': MAX_BADGE_SCORE,
        'badges': badges,
        'all_badges': all_badges,
    }


def compute_user_gamification(user: User) -> dict:
    """Bir öğrencinin katkı metriklerini, kazandığı rozetleri ve rozet puanını hesaplar."""
    user_notes = Note.query.filter_by(user_id=user.id).all()
    total_uploads = len(user_notes)
    approved = [n for n in user_notes if n.is_approved]
    approved_notes = len(approved)
    total_downloads = sum((n.download_count or 0) for n in approved)
    total_upvotes = sum((n.upvotes or 0) for n in approved)
    total_pages = sum((n.page_count or 1) for n in approved)
    distinct_courses = len({_course_identity(n.course_code, n.course_name) for n in approved})
    comments_count = Comment.query.filter_by(user_id=user.id).count()
    total_bookmarks_received = (
        db.session.query(func.count(Bookmark.id))
        .join(Note, Bookmark.note_id == Note.id)
        .filter(Note.user_id == user.id, Note.is_approved == True)
        .scalar()
        or 0
    )
    fulfilled_requests = (
        db.session.query(func.count(NoteRequest.id))
        .join(Note, NoteRequest.fulfilled_note_id == Note.id)
        .filter(
            NoteRequest.is_fulfilled == True,
            Note.user_id == user.id,
            Note.is_approved == True,
        )
        .scalar()
        or 0
    )

    return _build_gamification_dict(
        is_moderator=user.is_moderator,
        review_credit_count=user.review_credit_count or 0,
        total_uploads=total_uploads,
        approved_notes=approved_notes,
        total_downloads=total_downloads,
        total_upvotes=total_upvotes,
        comments_count=comments_count,
        total_pages=total_pages,
        distinct_courses=distinct_courses,
        total_bookmarks_received=int(total_bookmarks_received),
        fulfilled_requests=int(fulfilled_requests),
    )


def get_leaderboards(university: str = '', faculty: str = '') -> dict:
    """Kazanılan rozet puanlarına göre öğrenci, fakülte ve üniversite liderlik tablolarını döndürür."""
    all_users = User.query.all()
    all_user_ids = [u.id for u in all_users]

    note_stats_by_user: dict[int, tuple[int, int, int, int, int]] = {}
    distinct_courses_by_user: dict[int, set[str]] = {}
    comment_counts_by_user: dict[int, int] = {}
    bookmarks_received_by_user: dict[int, int] = {}
    fulfilled_by_user: dict[int, int] = {}

    if all_user_ids:
        note_rows = (
            db.session.query(
                Note.user_id,
                func.count(Note.id),
                func.coalesce(func.sum(case((Note.is_approved == True, 1), else_=0)), 0),
                func.coalesce(func.sum(case((Note.is_approved == True, func.coalesce(Note.download_count, 0)), else_=0)), 0),
                func.coalesce(func.sum(case((Note.is_approved == True, func.coalesce(Note.upvotes, 0)), else_=0)), 0),
                func.coalesce(func.sum(case((Note.is_approved == True, func.coalesce(Note.page_count, 1)), else_=0)), 0),
            )
            .filter(Note.user_id.in_(all_user_ids))
            .group_by(Note.user_id)
            .all()
        )
        for uid, uploads, approved_cnt, downloads_sum, upvotes_sum, pages_sum in note_rows:
            note_stats_by_user[uid] = (
                int(uploads or 0),
                int(approved_cnt or 0),
                int(downloads_sum or 0),
                int(upvotes_sum or 0),
                int(pages_sum or 0),
            )

        course_rows = (
            db.session.query(Note.user_id, Note.course_code, Note.course_name)
            .filter(Note.user_id.in_(all_user_ids), Note.is_approved == True)
            .all()
        )
        for uid, c_code, c_name in course_rows:
            distinct_courses_by_user.setdefault(uid, set()).add(_course_identity(c_code, c_name))

        comment_rows = (
            db.session.query(Comment.user_id, func.count(Comment.id))
            .filter(Comment.user_id.in_(all_user_ids))
            .group_by(Comment.user_id)
            .all()
        )
        for uid, c_cnt in comment_rows:
            comment_counts_by_user[uid] = int(c_cnt or 0)

        bm_rows = (
            db.session.query(Note.user_id, func.count(Bookmark.id))
            .join(Note, Bookmark.note_id == Note.id)
            .filter(Note.user_id.in_(all_user_ids), Note.is_approved == True)
            .group_by(Note.user_id)
            .all()
        )
        for uid, bm_cnt in bm_rows:
            bookmarks_received_by_user[uid] = int(bm_cnt or 0)

        req_rows = (
            db.session.query(Note.user_id, func.count(NoteRequest.id))
            .join(Note, NoteRequest.fulfilled_note_id == Note.id)
            .filter(
                NoteRequest.is_fulfilled == True,
                Note.user_id.in_(all_user_ids),
                Note.is_approved == True,
            )
            .group_by(Note.user_id)
            .all()
        )
        for uid, req_cnt in req_rows:
            fulfilled_by_user[uid] = int(req_cnt or 0)

    students = []
    fac_badge_totals: dict[tuple[str, str], list[int]] = {}
    uni_badge_totals: dict[str, list[int]] = {}

    for u in all_users:
        uploads, approved_cnt, downloads_sum, upvotes_sum, pages_sum = note_stats_by_user.get(u.id, (0, 0, 0, 0, 0))
        comments_cnt = comment_counts_by_user.get(u.id, 0)
        distinct_cnt = len(distinct_courses_by_user.get(u.id, set()))
        bm_cnt = bookmarks_received_by_user.get(u.id, 0)
        req_cnt = fulfilled_by_user.get(u.id, 0)

        stats = _build_gamification_dict(
            is_moderator=u.is_moderator,
            review_credit_count=u.review_credit_count or 0,
            total_uploads=uploads,
            approved_notes=approved_cnt,
            total_downloads=downloads_sum,
            total_upvotes=upvotes_sum,
            comments_count=comments_cnt,
            total_pages=pages_sum,
            distinct_courses=distinct_cnt,
            total_bookmarks_received=bm_cnt,
            fulfilled_requests=req_cnt,
        )

        badge_count = len(stats['badges'])
        badge_score = stats['contribution_score']

        if badge_score > 0 or badge_count > 0:
            fac_key = (u.university, u.faculty)
            fb = fac_badge_totals.setdefault(fac_key, [0, 0])
            fb[0] += badge_score
            fb[1] += badge_count

            ub = uni_badge_totals.setdefault(u.university, [0, 0])
            ub[0] += badge_score
            ub[1] += badge_count

        matches_filter = (
            (not university or u.university == university)
            and (not faculty or u.faculty == faculty)
        )
        if matches_filter and (stats['contribution_score'] > 0 or stats['total_uploads'] > 0 or u.is_moderator):
            students.append({
                'user': u,
                **stats,
            })

    students.sort(
        key=lambda row: (
            row['contribution_score'],
            len(row['badges']),
            row['approved_notes'],
            row['total_downloads'],
            row['total_upvotes'],
        ),
        reverse=True,
    )

    # Fakülte liderlik tablosu (öğrencilerin kazandığı rozet puanları toplamı + onaylı not istatistikleri)
    fac_query = db.session.query(
        Note.university,
        Note.faculty,
        func.count(Note.id).label('note_count'),
        func.coalesce(func.sum(Note.download_count), 0).label('downloads'),
        func.coalesce(func.sum(Note.upvotes), 0).label('upvotes'),
    ).filter(Note.is_approved == True)

    if university:
        fac_query = fac_query.filter(Note.university == university)
    if faculty:
        fac_query = fac_query.filter(Note.faculty == faculty)

    fac_map: dict[tuple[str, str], dict] = {}
    for uni_name, fac_name, note_count, downloads, upvotes in fac_query.group_by(Note.university, Note.faculty).all():
        score, b_count = fac_badge_totals.get((uni_name, fac_name), [0, 0])
        fac_map[(uni_name, fac_name)] = {
            'university': uni_name,
            'faculty': fac_name,
            'note_count': int(note_count),
            'downloads': int(downloads),
            'upvotes': int(upvotes),
            'badge_count': b_count,
            'score': score,
        }
    for (uni_name, fac_name), (score, b_count) in fac_badge_totals.items():
        if (university and uni_name != university) or (faculty and fac_name != faculty):
            continue
        if (uni_name, fac_name) not in fac_map:
            fac_map[(uni_name, fac_name)] = {
                'university': uni_name,
                'faculty': fac_name,
                'note_count': 0,
                'downloads': 0,
                'upvotes': 0,
                'badge_count': b_count,
                'score': score,
            }

    faculties = sorted(
        fac_map.values(),
        key=lambda r: (r['score'], r['badge_count'], r['note_count'], r['downloads']),
        reverse=True,
    )

    # Üniversite liderlik tablosu
    uni_rows = db.session.query(
        Note.university,
        func.count(Note.id).label('note_count'),
        func.coalesce(func.sum(Note.download_count), 0).label('downloads'),
        func.coalesce(func.sum(Note.upvotes), 0).label('upvotes'),
    ).filter(Note.is_approved == True).group_by(Note.university).all()

    uni_map: dict[str, dict] = {}
    for uni_name, note_count, downloads, upvotes in uni_rows:
        score, b_count = uni_badge_totals.get(uni_name, [0, 0])
        uni_map[uni_name] = {
            'university': uni_name,
            'note_count': int(note_count),
            'downloads': int(downloads),
            'upvotes': int(upvotes),
            'badge_count': b_count,
            'score': score,
        }
    for uni_name, (score, b_count) in uni_badge_totals.items():
        if uni_name not in uni_map:
            uni_map[uni_name] = {
                'university': uni_name,
                'note_count': 0,
                'downloads': 0,
                'upvotes': 0,
                'badge_count': b_count,
                'score': score,
            }

    universities = sorted(
        uni_map.values(),
        key=lambda r: (r['score'], r['badge_count'], r['note_count'], r['downloads']),
        reverse=True,
    )

    return {
        'students': students[:30],
        'faculties': faculties[:30],
        'universities': universities[:20],
    }
