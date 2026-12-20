"""
Katkı Puanı, Rozet Sistemi ve Üniversite / Fakülte / Öğrenci Liderlik Tablosu
"""

from sqlalchemy import case, func
from models import db, User, Note, Comment


BADGE_DEFINITIONS = [
    {
        'key': 'first_share',
        'name': 'İlk Paylaşım',
        'icon': 'fa-seedling',
        'color': 'success',
        'desc': 'İlk ders notunu yükleyerek dayanışmaya katıldı.',
    },
    {
        'key': 'approved_contributor',
        'name': 'Onaylı Paylaşımcı',
        'icon': 'fa-circle-check',
        'color': 'primary',
        'desc': 'En az 1 ders notu moderasyon onayından geçti.',
    },
    {
        'key': 'knowledge_ambassador',
        'name': 'Bilgi Elçisi',
        'icon': 'fa-award',
        'color': 'warning',
        'desc': '5 veya daha fazla onaylı ders notu paylaştı.',
    },
    {
        'key': 'popular_source',
        'name': 'Popüler Kaynak',
        'icon': 'fa-fire',
        'color': 'danger',
        'desc': 'Paylaştığı notlar toplamda 25+ kez indirildi.',
    },
    {
        'key': 'helpful_author',
        'name': 'Faydalı Kalem',
        'icon': 'fa-thumbs-up',
        'color': 'teal',
        'desc': 'Paylaştığı notlar 10+ faydalı oyu topladı.',
    },
    {
        'key': 'active_reviewer',
        'name': 'Aktif Değerlendirici',
        'icon': 'fa-comments',
        'color': 'info',
        'desc': 'Diğer öğrencilerin notlarına 5+ değerlendirme yaptı.',
    },
    {
        'key': 'faculty_rep',
        'name': 'Fakülte Temsilcisi',
        'icon': 'fa-shield-halved',
        'color': 'dark',
        'desc': 'Platformda gönüllü bölüm/fakülte moderatörü olarak görev yapıyor.',
    },
]


def _build_gamification_dict(
    *,
    is_moderator: bool,
    review_credit_count: int,
    total_uploads: int,
    approved_notes: int,
    total_downloads: int,
    total_upvotes: int,
    comments_count: int,
) -> dict:
    """Önceden toplanmış metriklerden katkı puanı, kazanılan rozetler ve ilerleme verilerini üretir."""
    contribution_score = (
        approved_notes * 20
        + total_downloads * 2
        + total_upvotes * 3
        + comments_count * 5
    )

    review_progress = max(comments_count, review_credit_count or 0)
    earned_keys = set()
    if total_uploads >= 1:
        earned_keys.add('first_share')
    if approved_notes >= 1:
        earned_keys.add('approved_contributor')
    if approved_notes >= 5:
        earned_keys.add('knowledge_ambassador')
    if total_downloads >= 25:
        earned_keys.add('popular_source')
    if total_upvotes >= 10:
        earned_keys.add('helpful_author')
    if review_progress >= 5:
        earned_keys.add('active_reviewer')
    if is_moderator:
        earned_keys.add('faculty_rep')

    progress_specs = {
        'first_share': (min(total_uploads, 1), 1, 'Yüklenen Not'),
        'approved_contributor': (min(approved_notes, 1), 1, 'Onaylı Not'),
        'knowledge_ambassador': (min(approved_notes, 5), 5, 'Onaylı Not'),
        'popular_source': (min(total_downloads, 25), 25, 'Toplam İndirme'),
        'helpful_author': (min(total_upvotes, 10), 10, 'Faydalı Oyu'),
        'active_reviewer': (min(review_progress, 5), 5, 'Değerlendirme'),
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
    return {
        'total_uploads': total_uploads,
        'approved_notes': approved_notes,
        'total_downloads': total_downloads,
        'total_upvotes': total_upvotes,
        'comments_count': comments_count,
        'contribution_score': contribution_score,
        'badges': badges,
        'all_badges': all_badges,
    }


def compute_user_gamification(user: User) -> dict:
    """Bir öğrencinin katkı metriklerini, puanını ve kazandığı rozetleri hesaplar."""
    user_notes = Note.query.filter_by(user_id=user.id).all()
    total_uploads = len(user_notes)
    approved = [n for n in user_notes if n.is_approved]
    approved_notes = len(approved)
    total_downloads = sum((n.download_count or 0) for n in approved)
    total_upvotes = sum((n.upvotes or 0) for n in approved)
    comments_count = Comment.query.filter_by(user_id=user.id).count()

    return _build_gamification_dict(
        is_moderator=user.is_moderator,
        review_credit_count=user.review_credit_count or 0,
        total_uploads=total_uploads,
        approved_notes=approved_notes,
        total_downloads=total_downloads,
        total_upvotes=total_upvotes,
        comments_count=comments_count,
    )


def get_leaderboards(university: str = '', faculty: str = '') -> dict:
    """Öğrenci, fakülte ve üniversite bazlı liderlik tablolarını döndürür."""
    user_query = User.query
    if university:
        user_query = user_query.filter(User.university == university)
    if faculty:
        user_query = user_query.filter(User.faculty == faculty)

    users = user_query.all()
    user_ids = [u.id for u in users]

    note_stats_by_user: dict[int, tuple[int, int, int, int]] = {}
    comment_counts_by_user: dict[int, int] = {}

    if user_ids:
        note_rows = (
            db.session.query(
                Note.user_id,
                func.count(Note.id),
                func.coalesce(func.sum(case((Note.is_approved == True, 1), else_=0)), 0),
                func.coalesce(func.sum(case((Note.is_approved == True, func.coalesce(Note.download_count, 0)), else_=0)), 0),
                func.coalesce(func.sum(case((Note.is_approved == True, func.coalesce(Note.upvotes, 0)), else_=0)), 0),
            )
            .filter(Note.user_id.in_(user_ids))
            .group_by(Note.user_id)
            .all()
        )
        for uid, uploads, approved_cnt, downloads_sum, upvotes_sum in note_rows:
            note_stats_by_user[uid] = (
                int(uploads or 0),
                int(approved_cnt or 0),
                int(downloads_sum or 0),
                int(upvotes_sum or 0),
            )

        comment_rows = (
            db.session.query(Comment.user_id, func.count(Comment.id))
            .filter(Comment.user_id.in_(user_ids))
            .group_by(Comment.user_id)
            .all()
        )
        for uid, c_cnt in comment_rows:
            comment_counts_by_user[uid] = int(c_cnt or 0)

    students = []
    for u in users:
        uploads, approved_cnt, downloads_sum, upvotes_sum = note_stats_by_user.get(u.id, (0, 0, 0, 0))
        comments_cnt = comment_counts_by_user.get(u.id, 0)
        stats = _build_gamification_dict(
            is_moderator=u.is_moderator,
            review_credit_count=u.review_credit_count or 0,
            total_uploads=uploads,
            approved_notes=approved_cnt,
            total_downloads=downloads_sum,
            total_upvotes=upvotes_sum,
            comments_count=comments_cnt,
        )
        if stats['total_uploads'] > 0 or stats['contribution_score'] > 0 or u.is_moderator:
            students.append({
                'user': u,
                **stats,
            })

    students.sort(
        key=lambda row: (row['contribution_score'], row['approved_notes'], row['total_downloads']),
        reverse=True,
    )

    # Fakülte liderlik tablosu (onaylı notlar üzerinden)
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

    faculties = []
    for uni_name, fac_name, note_count, downloads, upvotes in fac_query.group_by(Note.university, Note.faculty).all():
        score = int(note_count) * 20 + int(downloads) * 2 + int(upvotes) * 3
        faculties.append({
            'university': uni_name,
            'faculty': fac_name,
            'note_count': int(note_count),
            'downloads': int(downloads),
            'upvotes': int(upvotes),
            'score': score,
        })
    faculties.sort(key=lambda r: (r['score'], r['note_count']), reverse=True)

    # Üniversite liderlik tablosu
    uni_rows = db.session.query(
        Note.university,
        func.count(Note.id).label('note_count'),
        func.coalesce(func.sum(Note.download_count), 0).label('downloads'),
        func.coalesce(func.sum(Note.upvotes), 0).label('upvotes'),
    ).filter(Note.is_approved == True).group_by(Note.university).all()

    universities = []
    for uni_name, note_count, downloads, upvotes in uni_rows:
        score = int(note_count) * 20 + int(downloads) * 2 + int(upvotes) * 3
        universities.append({
            'university': uni_name,
            'note_count': int(note_count),
            'downloads': int(downloads),
            'upvotes': int(upvotes),
            'score': score,
        })
    universities.sort(key=lambda r: (r['score'], r['note_count']), reverse=True)

    return {
        'students': students[:30],
        'faculties': faculties[:30],
        'universities': universities[:20],
    }
