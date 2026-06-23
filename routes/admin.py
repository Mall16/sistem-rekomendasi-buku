from flask import Blueprint, render_template, redirect, url_for
from flask_login import login_required, current_user
from models import Book, User, Rating, Wishlist, db
import pandas as pd
import re
from flask import request, flash
from recommender import recommender

admin_bp = Blueprint('admin', __name__, url_prefix='/admin')

@admin_bp.route('/dashboard')
@login_required
def dashboard():
    if not current_user.is_admin:
        return redirect(url_for('user.dashboard'))
    # Mengambil jumlah total data dari database
    total_users = User.query.count()
    total_books = Book.query.count()
    total_ratings = Rating.query.count()

    return render_template(
        'admin/dashboard.html',
        total_users=total_users, 
        total_books=total_books, 
        total_ratings=total_ratings
        )


@admin_bp.route('/dataset', methods=['GET', 'POST'])
@login_required
def dataset():
    if not current_user.is_admin:
        return redirect(url_for('user.dashboard'))
        
    if request.method == 'POST':
        if 'books_csv' not in request.files:
            flash('Tidak ada file buku yang diunggah.', 'danger')
            return redirect(request.url)
            
        file = request.files['books_csv']
        if file.filename == '':
            flash('File tidak dipilih.', 'warning')
            return redirect(request.url)
            
        if file:
            try:
                # Cek ekstensi file
                if file.filename.endswith('.csv'):
                    df = pd.read_csv(file, sep=None, engine='python')
                elif file.filename.endswith(('.xls', '.xlsx')):
                    df = pd.read_excel(file)
                else:
                    flash('Format file tidak didukung. Harap unggah CSV atau Excel.', 'danger')
                    return redirect(request.url)
                    
                from models import db
                
                count = 0
                dropped_anomalies = 0

                # Cleaning text judul
                def clean_scraped_title(t):
                    t = str(t).strip()
                    
                    # 1. Hapus klausa spesifik yang mengganggu dari koma/titik dua sampai akhir
                    t = re.sub(r'(?i),\s*sebuah\s+novel.*', '', t)
                    
                    # 2. Hapus label penerbit (Lovrinz, dll) dan awalan Novel/Buku/Penerbitnya
                    t = re.sub(r'(?i)[:;,\-]?\s*(?:novel|buku|penerbit|publishing|\s)*lovrinz.*', '', t)
                    
                    # 3. Hapus deskripsi genre di belakang judul
                    t = re.sub(r'(?i)[:;,\-]?\s*novel\s+(romantis|islami|remaja|dewasa|sufistik).*', '', t)
                    t = re.sub(r'(?i)[:;,\-]?\s*buku\s+roman\s+monster.*', '', t)
                    t = re.sub(r'(?i)[:;,\-]?\s*kumpulan\s+cerita\s+dewasa.*', '', t)
                    t = re.sub(r'(?i)[:;,\-]?\s*baca\s+novel\s+romantis.*', '', t)
                    t = re.sub(r'(?i)[:;,\-]?\s*crazy\s+but\s+romantic\s+stories.*', '', t)
                    
                    # 4. Hapus Prefix (Novel Romansa ..., Novel Islami ...)
                    t = re.sub(r'(?i)^novel\s+(islami|romansa)[a-z\s\-]*\s+[\-\:]?\s*', '', t)
                    
                    # 5. Hapus kata gantung ("Novel", "Buku") di akhir teks jika ada karena sisa pemotongan
                    t = re.sub(r'(?i)[:;,\-]\s*(novel|buku|sebuah)?\s*$', '', t)
                    t = re.sub(r'(?i)\s+(novel|buku|sebuah)\s*$', '', t)
                    
                    # Membersihkan spasi ganda dan tanda baca yang tertinggal di akhir
                    t = re.sub(r'\s+', ' ', t).strip()
                    t = re.sub(r'[:;,\-]$', '', t).strip()
                    
                    # Konversi huruf kapital yang rapi
                    return t.title()
                
                for index, row in df.iterrows():
                    title = row.get('Judul')
                    
                    # CLEANING 1: Drop Missing Values (Nilai Kosong) pada Kunci Utama
                    if pd.isna(title):
                        dropped_anomalies += 1
                        continue
                        
                    # CLEANING 2: Validasi Teks Judul
                    title_str = clean_scraped_title(title)
                    if len(title_str) < 2 or title_str.lower() in ['null', 'nan', 'none']:
                        dropped_anomalies += 1
                        continue
                    if len(title_str) > 250:
                        title_str = title_str[:247] + '...'
                        
                    # CLEANING 3: Ekstraksi dan Validasi Rating
                    rating_raw = str(row.get('Rating', ''))
                    rating_match = re.search(r'([\d,.]+)', rating_raw)
                    avg_rating = 0.0
                    if rating_match:
                        try:
                            avg_rating = float(rating_match.group(1).replace(',', '.'))
                            # Tangani anomali hasil scraping (misal "45" karena terambil jumlah ulasan, bukan bintang)
                            if avg_rating > 5.0:
                                if avg_rating >= 10 and avg_rating <= 50:
                                    avg_rating = avg_rating / 10.0 # "45" -> "4.5"
                                else:
                                    avg_rating = 0.0 # Anomali parah, anggap 0
                        except ValueError:
                            avg_rating = 0.0
                    
                    # CLEANING 4: Format Genre
                    keyword = str(row.get('Keyword', '')).title().replace('Novel ', '')
                    if pd.isna(row.get('Keyword')) or keyword.strip() == '':
                        keyword = 'Lainnya'
                    
                    price = str(row.get('Harga', 'Gratis'))
                    if pd.isna(row.get('Harga')):
                        price = 'Gratis'
                        
                    author = str(row.get('Penulis', ''))
                    if pd.isna(row.get('Penulis')) or author.strip() in ['-', '']:
                        author = 'Unknown Author'
                    elif len(author) > 250:
                        author = author[:247] + '...'
                    
                    publisher = str(row.get('Penerbit', '-'))
                    if pd.isna(row.get('Penerbit')) or publisher.strip() in ['-', '']:
                        publisher = '-'
                    elif len(publisher) > 250:
                        publisher = publisher[:247] + '...'
                    
                    # CLEANING 5: Tahun
                    year_raw = row.get('Tahun', None)
                    year_val = None
                    if year_raw and not pd.isna(year_raw):
                        try:
                            year_val = int(str(year_raw)[:4])
                        except (ValueError, TypeError):
                            year_val = None
                    
                    # CLEANING 6: Halaman
                    page_raw = row.get('Halaman', None)
                    page_val = None
                    if page_raw and not pd.isna(page_raw):
                        try:
                            page_val = int(str(page_raw).replace('-', '0'))
                            if page_val == 0:
                                page_val = None
                        except (ValueError, TypeError):
                            page_val = None
                    
                    # Cek apakah buku sudah ada (berdasarkan judul)
                    book = Book.query.filter_by(title=title_str).first()
                    if not book:
                        book = Book(
                            title=title_str,
                            author=author,
                            genre=keyword,
                            price=price,
                            average_rating=avg_rating,
                            year_of_publication=year_val,
                            publisher=publisher,
                            page_count=page_val,
                            book_url=str(row.get('URL', '')),
                            image_url_l=str(row.get('Thumbnail_URL', '')),
                            thumbnail_local=str(row.get('Thumbnail_Lokal', ''))
                        )
                        db.session.add(book)
                        count += 1
                
                db.session.commit()
                flash_msg = f'Berhasil memproses dataset. {count} buku baru ditambahkan.'
                if dropped_anomalies > 0:
                    flash_msg += f' (Tahap Data Cleaning: {dropped_anomalies} baris data anomali hasil scraping dibuang/dibersihkan secara otomatis)'
                flash(flash_msg, 'success')
                
                # Hapus auto-training agar bisa dilakukan step-by-step
                # if count > 0:
                #     success = recommender.train()
                
            except Exception as e:
                flash(f'Terjadi kesalahan saat memproses file: {str(e)}', 'danger')
                
        return redirect(url_for('admin.dataset'))
        
    return render_template('admin/dataset.html', 
        is_trained=recommender.is_trained, 
        is_preprocessed=recommender.is_preprocessed,
        preprocessing_samples=recommender.preprocessing_samples)

@admin_bp.route('/evaluation')
@login_required
def evaluation():
    if not current_user.is_admin:
        return redirect(url_for('user.dashboard'))
        
    metrics = None
    if recommender.is_trained:
        metrics = recommender.evaluate_model()
        
    return render_template('admin/evaluation.html',
        is_trained=recommender.is_trained,
        metrics=metrics)

@admin_bp.route('/simulation', methods=['GET', 'POST'])
@login_required
def simulation():
    if not current_user.is_admin:
        return redirect(url_for('user.dashboard'))
        
    all_books = Book.query.all()
    target_book_id = None
    search_query = None
    simulation_results = None
    
    if request.method == 'POST':
        target_book_id = request.form.get('target_book_id', type=int)
        search_query = request.form.get('search_query', '').strip()
        
    # Support GET parameter for direct linking
    if not target_book_id and request.args.get('book_id'):
        target_book_id = request.args.get('book_id', type=int)
        
    if recommender.is_trained:
        if target_book_id:
            simulation_results = recommender.simulate_calculation(target_book_id, top_n=10)
        elif search_query:
            simulation_results = recommender.simulate_keyword_search(search_query, top_n=10)
            
    return render_template('admin/simulation.html', 
        all_books=all_books,
        target_book_id=target_book_id,
        search_query=search_query,
        is_trained=recommender.is_trained,
        results=simulation_results)

@admin_bp.route('/run_preprocessing', methods=['POST'])
@login_required
def run_preprocessing():
    if not current_user.is_admin:
        return redirect(url_for('user.dashboard'))
        
    success = recommender.run_preprocessing()
    if success:
        flash('Data berhasil diproses (NLP Preprocessing selesai).', 'success')
    else:
        flash('Gagal memproses data. Pastikan ada buku di database.', 'danger')
        
    return redirect(url_for('admin.dataset'))

@admin_bp.route('/run_training', methods=['POST'])
@login_required
def run_training():
    if not current_user.is_admin:
        return redirect(url_for('user.dashboard'))
        
    success = recommender.run_training()
    if success:
        flash('Model rekomendasi berhasil dilatih (TF-IDF & Cosine Similarity selesai).', 'success')
    else:
        flash('Gagal melatih model. Pastikan pre-processing sudah dilakukan.', 'danger')
        
    return redirect(url_for('admin.dataset'))

@admin_bp.route('/books')
@login_required
def manage_books():
    if not current_user.is_admin:
        return redirect(url_for('user.dashboard'))
    all_books = Book.query.all()
    return render_template('admin/manage_books.html', books=all_books)

@admin_bp.route('/book/<int:book_id>/edit', methods=['GET', 'POST'])
@login_required
def edit_book(book_id):
    if not current_user.is_admin:
        return redirect(url_for('user.dashboard'))
    book = Book.query.get_or_404(book_id)
    if request.method == 'POST':
        book.title = request.form.get('title')
        book.author = request.form.get('author')
        book.year_of_publication = request.form.get('year')
        db.session.commit()
        flash('Data buku berhasil diperbarui!', 'success')
        return redirect(url_for('admin.manage_books'))
    return render_template('admin/edit_book.html', book=book)

@admin_bp.route('/book/<int:book_id>/delete', methods=['POST'])
@login_required
def delete_book(book_id):
    if not current_user.is_admin:
        return redirect(url_for('user.dashboard'))
    book = Book.query.get_or_404(book_id)
    
    # Perlu menghapus record yang terkait (Wishlist/Rating) terlebih dahulu jika ada
    # sqlalchemy akan otomatis handle jika di-set cascade, tapi untuk aman kita hapus
    Wishlist.query.filter_by(book_id=book.id).delete()
    Rating.query.filter_by(book_id=book.id).delete()
    
    db.session.delete(book)
    db.session.commit()
    flash('Buku berhasil dihapus.', 'success')
    return redirect(url_for('admin.manage_books'))

@admin_bp.route('/users')
@login_required
def manage_users():
    if not current_user.is_admin:
        return redirect(url_for('user.dashboard'))
    users = User.query.all()
    return render_template('admin/manage_users.html', users=users)
