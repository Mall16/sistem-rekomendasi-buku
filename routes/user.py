from flask import Blueprint, render_template, redirect, url_for
from flask_login import login_required, current_user
from models import db, Book, Wishlist
from recommender import recommender

user_bp = Blueprint('user', __name__)

@user_bp.route('/')
@user_bp.route('/dashboard')
def dashboard():
    if current_user.is_authenticated and current_user.is_admin:
        return redirect(url_for('admin.dashboard'))
    
    # Mengumpulkan buku berdasarkan genre yang populer (sesuai Keyword CSV yang diparsing)
    genres = ['Romantis', 'Fantasi', 'Misteri', 'Fiksi', 'Sains', 'Sejarah']
    books_by_genre = {}
    for g in genres:
        books = Book.query.filter_by(genre=g).order_by(Book.average_rating.desc()).limit(6).all()
        if books:
            books_by_genre[g] = books
            
    # Fallback jika belum ada buku ber-genre di database
    recent_books = []
    if not books_by_genre:
        recent_books = Book.query.order_by(Book.average_rating.desc()).limit(12).all()
        
    return render_template('user/dashboard.html', books_by_genre=books_by_genre, recent_books=recent_books)

from flask import request

@user_bp.route('/books')
def books():
    q = request.args.get('q', '').strip()
    genre = request.args.get('genre', '').strip()
    sort = request.args.get('sort', '').strip()
    
    query = Book.query
    
    matching_ids = []
    if q:
        if recommender.is_trained:
            # Gunakan TF-IDF (Sistem Rekomendasi) untuk pencarian pintar
            sim_results = recommender.simulate_keyword_search(q, top_n=100)
            if sim_results and sim_results['similarities']:
                matching_ids = [s['book_id'] for s in sim_results['similarities']]
                query = query.filter(Book.id.in_(matching_ids))
            else:
                # Fallback jika TF-IDF tidak menemukan apa-apa
                query = query.filter(Book.title.ilike(f'%{q}%'))
        else:
            # Fallback jika model belum di-training
            query = query.filter(Book.title.ilike(f'%{q}%'))
        
    if genre:
        query = query.filter(Book.genre == genre)
        
    # Apply sorting
    if sort == 'rating_desc':
        query = query.order_by(Book.average_rating.desc())
    elif sort == 'alpha_asc':
        query = query.order_by(Book.title.asc())
    elif sort == 'alpha_desc':
        query = query.order_by(Book.title.desc())
    elif sort == 'year_desc':
        query = query.order_by(Book.year_of_publication.desc())
        
    all_books = query.limit(50).all() # Limit agar tidak berat saat pencarian
    
    # Preserve Cosine Similarity sorting if user searched but didn't specify a sort order
    if q and not sort and matching_ids:
        book_dict = {b.id: b for b in all_books}
        all_books = [book_dict[bid] for bid in matching_ids if bid in book_dict]
    
    # Ambil daftar genre dinamis untuk dropdown
    genres = [g[0] for g in db.session.query(Book.genre).distinct().all() if g[0]]
    
    # Deteksi AJAX request
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return render_template('user/partials/_book_grid.html', books=all_books)
        
    return render_template('user/books.html', books=all_books, genres=genres)

@user_bp.route('/book/<int:book_id>')
def book_detail(book_id):
    book = Book.query.get_or_404(book_id)
    similar_books = recommender.get_similar_books(book_id, num_recommendations=5)
    
    # Cek apakah buku sudah ada di wishlist user
    in_wishlist = None
    if current_user.is_authenticated:
        in_wishlist = Wishlist.query.filter_by(user_id=current_user.id, book_id=book_id).first()
    
    return render_template('user/book_detail.html', book=book, similar_books=similar_books, in_wishlist=in_wishlist)

@user_bp.route('/recommendations')
def recommendations():
    recommended_books = []
    is_personalized = False
    if current_user.is_authenticated:
        res = recommender.get_user_recommendations(current_user.id, num_recommendations=30)
        if isinstance(res, tuple):
            recommended_books, is_personalized = res
        else:
            recommended_books = res
    return render_template('user/recommendations.html', recommended_books=recommended_books, is_personalized=is_personalized)

@user_bp.route('/wishlist')
@login_required
def wishlist():
    user_wishlist = Wishlist.query.filter_by(user_id=current_user.id).all()
    return render_template('user/wishlist.html', wishlist=user_wishlist)

@user_bp.route('/add_wishlist/<int:book_id>', methods=['POST'])
@login_required
def add_wishlist(book_id):
    from models import db
    from flask import flash
    book = Book.query.get_or_404(book_id)
    existing = Wishlist.query.filter_by(user_id=current_user.id, book_id=book_id).first()
    if not existing:
        new_wishlist = Wishlist(user_id=current_user.id, book_id=book_id)
        db.session.add(new_wishlist)
        db.session.commit()
        flash(f'"{book.title}" berhasil ditambahkan ke wishlist Anda!', 'success')
    else:
        flash(f'"{book.title}" sudah ada di dalam wishlist Anda.', 'warning')
    return redirect(url_for('user.book_detail', book_id=book_id))

@user_bp.route('/remove_wishlist/<int:wishlist_id>', methods=['POST'])
@login_required
def remove_wishlist(wishlist_id):
    from models import db
    from flask import flash
    
    wishlist_item = Wishlist.query.get_or_404(wishlist_id)
    
    # Pastikan user hanya bisa menghapus wishlist miliknya sendiri
    if wishlist_item.user_id != current_user.id:
        flash('Anda tidak memiliki akses untuk menghapus item ini.', 'danger')
        return redirect(url_for('user.wishlist'))
        
    book_id = wishlist_item.book_id
    db.session.delete(wishlist_item)
    db.session.commit()
    flash('Buku berhasil dihapus dari wishlist.', 'success')
    
    # Kembali ke halaman sebelumnya (detail buku atau wishlist)
    next_page = request.form.get('next') or url_for('user.wishlist')
    return redirect(next_page)

@user_bp.route('/rate_book/<int:book_id>', methods=['POST'])
@login_required
def rate_book(book_id):
    from models import db, Rating
    from flask import flash, request
    book = Book.query.get_or_404(book_id)
    rating_value = request.form.get('rating', type=int)
    
    if not rating_value or rating_value < 1 or rating_value > 5:
        flash('Nilai rating tidak valid. Harap berikan nilai 1-5.', 'danger')
        return redirect(url_for('user.book_detail', book_id=book_id))
        
    existing_rating = Rating.query.filter_by(user_id=current_user.id, book_id=book_id).first()
    
    if existing_rating:
        existing_rating.rating = rating_value
        flash(f'Rating untuk "{book.title}" berhasil diperbarui menjadi {rating_value} bintang!', 'success')
    else:
        new_rating = Rating(user_id=current_user.id, book_id=book_id, rating=rating_value)
        db.session.add(new_rating)
        flash(f'Berhasil memberikan rating {rating_value} bintang pada "{book.title}"!', 'success')
        
    db.session.commit()
    return redirect(url_for('user.book_detail', book_id=book_id))

@user_bp.route('/profile')
@login_required
def profile():
    from models import Rating
    total_wishlist = Wishlist.query.filter_by(user_id=current_user.id).count()
    total_ratings = Rating.query.filter_by(user_id=current_user.id).count()
    return render_template('user/profile.html', total_wishlist=total_wishlist, total_ratings=total_ratings)
