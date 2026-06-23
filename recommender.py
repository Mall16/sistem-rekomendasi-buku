import math
import re
import os
import pickle
from models import Book, Wishlist, Rating

try:
    from Sastrawi.Stemmer.StemmerFactory import StemmerFactory
    from Sastrawi.StopWordRemover.StopWordRemoverFactory import StopWordRemoverFactory
    HAS_SASTRAWI = True
except ImportError:
    HAS_SASTRAWI = False

class RecommenderSystem:
    def __init__(self):
        self.book_ids = []          # List id buku, urutan sesuai index
        self.documents = []         # List feature strings yang sudah diproses
        self.vocabulary = []        # List unik semua kata (term)
        self.vocab_index = {}       # Mapping kata -> index di vocabulary
        self.idf = {}               # Dictionary nilai IDF untuk pencarian keyword
        self.tfidf_matrix = []      # Matriks TF-IDF: list of dict {term_index: weight}
        self.similarity_matrix = [] # Matriks Cosine Similarity
        self.is_preprocessed = False
        self.is_trained = False
        self.preprocessing_samples = []
        self.stem_cache = {}        # Cache untuk menyimpan hasil stemming kata unik
        
        if HAS_SASTRAWI:
            self.stemmer = StemmerFactory().create_stemmer()
            self.stopword = StopWordRemoverFactory().create_stop_word_remover()
            
        # Coba load model yang sudah tersimpan
        self.load_model()
            
    # ===================================================================
    # MODEL PERSISTENCE (SAVE / LOAD)
    # ===================================================================
    def save_model(self, filepath='model_data.pkl'):
        """Menyimpan state hasil training ke dalam file."""
        data = {
            'book_ids': self.book_ids,
            'documents': self.documents,
            'vocabulary': self.vocabulary,
            'vocab_index': self.vocab_index,
            'idf': getattr(self, 'idf', {}),
            'tfidf_matrix': self.tfidf_matrix,
            'preprocessing_samples': self.preprocessing_samples,
            'is_preprocessed': self.is_preprocessed,
            'is_trained': self.is_trained
        }
        try:
            with open(filepath, 'wb') as f:
                pickle.dump(data, f)
            return True
        except Exception as e:
            print(f"Error saving model: {e}")
            return False

    def load_model(self, filepath='model_data.pkl'):
        """Memuat state hasil training dari file jika ada."""
        if os.path.exists(filepath):
            try:
                with open(filepath, 'rb') as f:
                    data = pickle.load(f)
                self.book_ids = data.get('book_ids', [])
                self.documents = data.get('documents', [])
                self.vocabulary = data.get('vocabulary', [])
                self.vocab_index = data.get('vocab_index', {})
                self.idf = data.get('idf', {})
                self.tfidf_matrix = data.get('tfidf_matrix', [])
                self.preprocessing_samples = data.get('preprocessing_samples', [])
                self.is_preprocessed = data.get('is_preprocessed', False)
                self.is_trained = data.get('is_trained', False)
                return True
            except Exception as e:
                print(f"Error loading model: {e}")
                return False
        return False
            
    # ===================================================================
    # TAHAP TEXT PREPROCESSING
    # ===================================================================
    def preprocess_text(self, text):
        """
        Fungsi untuk memproses teks: Case folding, punctuation removal, 
        stopword removal (Sastrawi), dan stemming (Sastrawi).
        """
        if not isinstance(text, str):
            return ""
            
        # 1. Case Folding
        text = text.lower()
        
        # 2. Punctuation Removal (Hanya ambil huruf dan spasi)
        text = re.sub(r'[^a-z\s]', ' ', text)
        text = re.sub(r'\s+', ' ', text).strip()
        
        if HAS_SASTRAWI:
            # 3. Stopword Removal
            text = self.stopword.remove(text)
            # 4. Stemming dengan word-level caching
            if not hasattr(self, 'stem_cache'):
                self.stem_cache = {}
            words = text.split()
            stemmed_words = []
            for w in words:
                if w not in self.stem_cache:
                    self.stem_cache[w] = self.stemmer.stem(w)
                stemmed_words.append(self.stem_cache[w])
            text = " ".join(stemmed_words)
            
        return text
    
    # ===================================================================
    # TAHAP 1: PREPROCESSING DATA BUKU
    # ===================================================================
    def run_preprocessing(self):
        """
        Tahap 1: Mengambil seluruh buku dari database dan mengekstrak fitur teks.
        Menggunakan struktur data dasar Python (list & dict), tanpa Pandas.
        """
        books = Book.query.all()
        if not books:
            self.is_preprocessed = False
            return False
            
        self.book_ids = []
        self.documents = []
        self.preprocessing_samples = []
        
        for idx, b in enumerate(books):
            genre = str(b.genre) if b.genre else ""
            author = str(b.author) if b.author else ""
            title = str(b.title) if b.title else ""
            
            # Genre di-duplikasi agar bobotnya lebih tinggi (feature weighting)
            raw_features = f"{genre} {genre} {author} {title}"
            clean_features = self.preprocess_text(raw_features)
            
            self.book_ids.append(b.id)
            self.documents.append(clean_features)
            
            # Simpan 10 sampel pertama untuk ditampilkan di halaman admin
            if idx < 10:
                self.preprocessing_samples.append({
                    'title': b.title,
                    'raw': raw_features,
                    'clean': clean_features
                })
            
        self.is_preprocessed = True
        self.is_trained = False  # Reset training karena data berubah
        return True
    
    # ===================================================================
    # TAHAP 2: PERHITUNGAN TF-IDF
    # ===================================================================
    def _compute_tf(self, document_tokens):
        """
        Menghitung Term Frequency (TF) untuk satu dokumen.
        Rumus: TF(t, d) = jumlah_kemunculan_t / total_kata_dalam_d
        
        Parameters:
            document_tokens (list): Daftar kata-kata dalam dokumen.
        Returns:
            dict: {kata: nilai_tf}
        """
        tf = {}
        total_terms = len(document_tokens)
        if total_terms == 0:
            return tf
            
        # Hitung frekuensi setiap kata
        for term in document_tokens:
            tf[term] = tf.get(term, 0) + 1
            
        # Bagi dengan total kata dalam dokumen
        for term in tf:
            tf[term] = tf[term] / total_terms
            
        return tf
    
    def _compute_idf(self, all_documents_tokens):
        """
        Menghitung Inverse Document Frequency (IDF) untuk seluruh korpus.
        Rumus: IDF(t) = log((1 + N) / (1 + df_t)) + 1
        Menggunakan smoothing agar tidak ada pembagian nol.
        
        Parameters:
            all_documents_tokens (list of list): Semua dokumen dalam bentuk token.
        Returns:
            dict: {kata: nilai_idf}
        """
        N = len(all_documents_tokens)
        idf = {}
        
        # Hitung Document Frequency: berapa dokumen yang mengandung kata t
        df = {}
        for doc_tokens in all_documents_tokens:
            # Gunakan set agar satu kata hanya dihitung sekali per dokumen
            unique_terms = set(doc_tokens)
            for term in unique_terms:
                df[term] = df.get(term, 0) + 1
        
        # Hitung IDF dengan smoothing (rumus sklearn-compatible)
        for term, doc_count in df.items():
            idf[term] = math.log((1 + N) / (1 + doc_count)) + 1
            
        return idf
    
    def _compute_tfidf_matrix(self):
        """
        Menghitung matriks TF-IDF secara manual untuk seluruh dokumen.
        Setiap dokumen direpresentasikan sebagai vektor sparse (dictionary).
        Lalu dilakukan L2 Normalization.
        
        Returns:
            list of dict: [{vocab_index: tfidf_weight}, ...] untuk setiap dokumen
        """
        # Tokenisasi semua dokumen
        all_tokens = []
        for doc in self.documents:
            tokens = doc.split() if doc else []
            all_tokens.append(tokens)
        
        # Bangun vocabulary (daftar kata unik)
        vocab_set = set()
        for tokens in all_tokens:
            vocab_set.update(tokens)
        self.vocabulary = sorted(list(vocab_set))
        self.vocab_index = {term: i for i, term in enumerate(self.vocabulary)}
        
        # Hitung IDF untuk seluruh korpus
        self.idf = self._compute_idf(all_tokens)
        
        # Hitung TF-IDF untuk setiap dokumen
        tfidf_matrix = []
        for tokens in all_tokens:
            tf = self._compute_tf(tokens)
            
            # Hitung TF-IDF = TF * IDF (sparse vector)
            tfidf_vector = {}
            for term, tf_val in tf.items():
                if term in self.vocab_index:
                    tfidf_val = tf_val * self.idf.get(term, 0)
                    tfidf_vector[self.vocab_index[term]] = tfidf_val
            
            # L2 Normalization: bagi setiap bobot dengan panjang vektor
            # ||v|| = sqrt(sum(v_i^2))
            norm = math.sqrt(sum(val ** 2 for val in tfidf_vector.values()))
            if norm > 0:
                for key in tfidf_vector:
                    tfidf_vector[key] = tfidf_vector[key] / norm
                    
            tfidf_matrix.append(tfidf_vector)
            
        return tfidf_matrix
    
    # ===================================================================
    # TAHAP 3: PERHITUNGAN COSINE SIMILARITY MANUAL
    # ===================================================================
    def _cosine_similarity_pair(self, vec_a, vec_b):
        """
        Menghitung Cosine Similarity antara dua vektor sparse.
        Karena vektor sudah di-normalisasi L2, Cosine Similarity = Dot Product.
        """
        dot_product = 0.0
        # Iterasi pada vektor yang lebih kecil untuk optimasi
        if len(vec_a) > len(vec_b):
            vec_a, vec_b = vec_b, vec_a
            
        for key, val in vec_a.items():
            if key in vec_b:
                dot_product += val * vec_b[key]
        return dot_product
    
    # Matriks NxN telah dihapus karena terlalu berat untuk Python murni (O(N^2)).
    # Cosine Similarity akan dihitung secara dinamis (on-demand) pada fungsi rekomendasi.
    
    # ===================================================================
    # TAHAP TRAINING (TF-IDF)
    # ===================================================================
    def run_training(self):
        """
        Tahap 2: Menghitung TF-IDF secara manual dari data preprocessing.
        Cosine similarity akan dihitung on-the-fly saat dibutuhkan.
        """
        if not self.is_preprocessed or not self.documents:
            success = self.run_preprocessing()
            if not success:
                return False
        
        # Hitung matriks TF-IDF secara manual
        self.tfidf_matrix = self._compute_tfidf_matrix()
        
        self.is_trained = True
        
        # Simpan hasil training ke file
        self.save_model()
        
        return True
        
    def train(self):
        """
        Fungsi wrapper untuk menjalankan kedua proses sekaligus.
        """
        if self.run_preprocessing():
            return self.run_training()
        return False
    
    # ===================================================================
    # FUNGSI REKOMENDASI
    # ===================================================================
    def get_similar_books(self, book_id, num_recommendations=5):
        """
        Mendapatkan buku serupa berdasarkan satu book_id (On-Demand Cosine Similarity).
        """
        if not self.is_trained or not self.tfidf_matrix:
            return []
                
        # Cari index dari book_id
        if book_id not in self.book_ids:
            return []
        idx = self.book_ids.index(book_id)
        target_vec = self.tfidf_matrix[idx]
        
        # Hitung similarity HANYA untuk buku target ini vs semua buku lain
        sim_scores = []
        for i, vec in enumerate(self.tfidf_matrix):
            score = self._cosine_similarity_pair(target_vec, vec)
            sim_scores.append((i, score))
        
        # Sortir berdasarkan skor tertinggi (descending)
        sim_scores = sorted(sim_scores, key=lambda x: x[1], reverse=True)
        
        # Ambil top N (lewati index 0 karena itu buku itu sendiri)
        top_indices = [i[0] for i in sim_scores[1:num_recommendations+1]]
        top_book_ids = [self.book_ids[i] for i in top_indices]
        
        # Fetch book objects dari database
        recommended_books = []
        for bid in top_book_ids:
            b = Book.query.get(bid)
            if b:
                recommended_books.append(b)
                
        return recommended_books

    def get_user_recommendations(self, user_id, num_recommendations=10):
        """
        Mendapatkan rekomendasi berdasarkan riwayat Wishlist dan Rating user.
        Dihitung secara dinamis agar performa Python murni tetap cepat.
        """
        if not self.is_trained or not self.tfidf_matrix:
            # Fallback jika model belum dilatih oleh admin
            top_rated = Book.query.filter(Book.average_rating.isnot(None)).order_by(Book.average_rating.desc()).limit(num_recommendations).all()
            return top_rated, False
                
        # 1. Kumpulkan buku yang disukai user (Wishlist + Rating >= 4)
        liked_book_ids = set()
        
        wishlists = Wishlist.query.filter_by(user_id=user_id).all()
        for w in wishlists:
            liked_book_ids.add(w.book_id)
            
        high_ratings = Rating.query.filter(Rating.user_id == user_id, Rating.rating >= 4).all()
        for r in high_ratings:
            liked_book_ids.add(r.book_id)
            
        if not liked_book_ids:
            # Fallback: Top Rated Books
            top_rated = Book.query.filter(Book.average_rating.isnot(None)).order_by(Book.average_rating.desc()).limit(num_recommendations).all()
            return top_rated, False  # False artinya bukan hasil personalisasi
            
        # 2. Kumpulkan rekomendasi dari semua buku yang disukai secara dinamis
        aggregate_scores = {}  # {book_id: total_score}
        
        for liked_id in liked_book_ids:
            if liked_id not in self.book_ids:
                continue
            idx = self.book_ids.index(liked_id)
            target_vec = self.tfidf_matrix[idx]
            
            # Hitung similarity on the fly
            for i, vec in enumerate(self.tfidf_matrix):
                book_id = self.book_ids[i]
                # Jangan merekomendasikan buku yang sudah di-like/wishlist
                if book_id not in liked_book_ids:
                    score = self._cosine_similarity_pair(target_vec, vec)
                    if score > 0:
                        if book_id not in aggregate_scores:
                            aggregate_scores[book_id] = 0
                        aggregate_scores[book_id] += score
                    
        # 3. Sortir dan ambil top N
        sorted_scores = sorted(aggregate_scores.items(), key=lambda x: x[1], reverse=True)
        top_book_ids = [item[0] for item in sorted_scores[:num_recommendations]]
        
        # Fetch book objects dari database
        recommended_books = []
        for bid in top_book_ids:
            b = Book.query.get(bid)
            if b:
                recommended_books.append(b)
        return recommended_books, True

    # ===================================================================
    # SIMULASI PERHITUNGAN (UNTUK PEMBUKTIAN SKRIPSI)
    # ===================================================================
    def simulate_calculation(self, target_book_id, top_n=5):
        """
        Mensimulasikan perhitungan TF-IDF dan Cosine Similarity untuk satu buku target
        terhadap buku-buku lainnya. Mengembalikan detail perhitungan matematisnya.
        """
        if not self.is_trained or target_book_id not in self.book_ids:
            return None
            
        idx = self.book_ids.index(target_book_id)
        target_vec = self.tfidf_matrix[idx]
        
        # 1. Detail TF-IDF Target Book
        # Ambil term yang memiliki bobot > 0
        target_terms = []
        for term, term_idx in self.vocab_index.items():
            weight = target_vec.get(term_idx, 0)
            if weight > 0:
                target_terms.append({'term': term, 'weight': weight})
                
        # Sort term berdasarkan bobot tertinggi
        target_terms = sorted(target_terms, key=lambda x: x['weight'], reverse=True)
        
        # 2. Hitung Cosine Similarity dengan detail perkalian
        similarities = []
        for i, vec in enumerate(self.tfidf_matrix):
            if i == idx:
                continue
                
            dot_product = 0.0
            shared_terms = []
            
            # Cari term yang sama-sama ada di kedua dokumen (weight > 0 di keduanya)
            for term, term_idx in self.vocab_index.items():
                w1 = target_vec.get(term_idx, 0)
                w2 = vec.get(term_idx, 0)
                
                if w1 > 0 and w2 > 0:
                    product = w1 * w2
                    dot_product += product
                    shared_terms.append({
                        'term': term,
                        'w1': w1,
                        'w2': w2,
                        'product': product
                    })
                    
            if dot_product > 0:
                # Sort shared terms berdasarkan hasil kali terbesar
                shared_terms = sorted(shared_terms, key=lambda x: x['product'], reverse=True)
                
                similarities.append({
                    'book_id': self.book_ids[i],
                    'score': dot_product,
                    'shared_terms': shared_terms
                })
                
        # Sort berdasarkan score tertinggi dan ambil Top N
        similarities = sorted(similarities, key=lambda x: x['score'], reverse=True)[:top_n]
        
        # Fetch book details
        target_book = Book.query.get(target_book_id)
        
        for sim in similarities:
            b = Book.query.get(sim['book_id'])
            sim['book_title'] = b.title if b else "Unknown Book"
            sim['book_author'] = b.author if b else "Unknown"
            sim['book_genre'] = b.genre if b else "-"
            
        # 3. Bangun representasi Matriks TF-IDF (hanya untuk target dan top N rekomendasi)
        # Ambil 10 term teratas dari buku target sebagai kolom fitur
        top_feature_terms = [t['term'] for t in target_terms[:10]]
        
        matrix_representation = []
        
        # Row 1: Target Book
        row_target = {
            'title': target_book.title,
            'genre': target_book.genre or '-',
            'weights': []
        }
        for term in top_feature_terms:
            term_idx = self.vocab_index.get(term)
            weight = target_vec.get(term_idx, 0) if term_idx is not None else 0
            row_target['weights'].append(weight)
        matrix_representation.append(row_target)
        
        # Rows: Recommended Books
        for sim in similarities:
            b_idx = self.book_ids.index(sim['book_id'])
            b_vec = self.tfidf_matrix[b_idx]
            
            row_sim = {
                'title': sim['book_title'],
                'genre': sim['book_genre'],
                'weights': []
            }
            for term in top_feature_terms:
                term_idx = self.vocab_index.get(term)
                weight = b_vec.get(term_idx, 0) if term_idx is not None else 0
                row_sim['weights'].append(weight)
            matrix_representation.append(row_sim)
            
        return {
            'target_book': target_book,
            'target_terms': target_terms[:20], # Tampilkan top 20 term
            'similarities': similarities,
            'matrix_features': top_feature_terms,
            'matrix_rows': matrix_representation
        }

    # ===================================================================
    # SIMULASI PENCARIAN BERDASARKAN KEYWORD
    # ===================================================================
    def simulate_keyword_search(self, keyword, top_n=10):
        """
        Mensimulasikan pencarian buku berdasarkan kata kunci.
        Keyword diproses menjadi vektor TF-IDF, lalu dihitung Cosine Similarity-nya 
        terhadap seluruh vektor buku di database.
        """
        if not self.is_trained or not keyword:
            return None
            
        # 1. Preprocessing keyword
        clean_keyword = self.preprocess_text(keyword)
        tokens = clean_keyword.split()
        if not tokens:
            return None
            
        # 2. Hitung vektor TF-IDF untuk keyword
        tf = self._compute_tf(tokens)
        keyword_vec = {}
        for term, tf_val in tf.items():
            if term in self.vocab_index:
                tfidf_val = tf_val * self.idf.get(term, 0)
                keyword_vec[self.vocab_index[term]] = tfidf_val
                
        # Normalisasi L2 vektor keyword
        norm = math.sqrt(sum(val ** 2 for val in keyword_vec.values()))
        if norm > 0:
            for key in keyword_vec:
                keyword_vec[key] = keyword_vec[key] / norm
                
        # Simpan term dari keyword yang valid di vocabulary
        target_terms = []
        for term, term_idx in self.vocab_index.items():
            weight = keyword_vec.get(term_idx, 0)
            if weight > 0:
                target_terms.append({'term': term, 'weight': weight})
        target_terms = sorted(target_terms, key=lambda x: x['weight'], reverse=True)
        
        # 3. Hitung Cosine Similarity ke semua buku
        similarities = []
        for i, vec in enumerate(self.tfidf_matrix):
            dot_product = 0.0
            shared_terms = []
            
            for term, term_idx in self.vocab_index.items():
                w1 = keyword_vec.get(term_idx, 0)
                w2 = vec.get(term_idx, 0)
                
                if w1 > 0 and w2 > 0:
                    product = w1 * w2
                    dot_product += product
                    shared_terms.append({
                        'term': term,
                        'w1': w1,
                        'w2': w2,
                        'product': product
                    })
                    
            if dot_product > 0:
                shared_terms = sorted(shared_terms, key=lambda x: x['product'], reverse=True)
                similarities.append({
                    'book_id': self.book_ids[i],
                    'score': dot_product,
                    'shared_terms': shared_terms
                })
                
        # Sort by score DESC
        similarities = sorted(similarities, key=lambda x: x['score'], reverse=True)
        
        # Jika diminta, ambil top_n. Namun jika user ingin melihat SEMUA buku yang matching,
        # kita ambil yang scores-nya > 0
        top_similarities = similarities[:top_n]
        
        # Fetch data buku
        for sim in top_similarities:
            b = Book.query.get(sim['book_id'])
            sim['book_title'] = b.title if b else "Unknown Book"
            sim['book_author'] = b.author if b else "Unknown"
            sim['book_genre'] = b.genre if b else "-"
            
        # Matriks TF-IDF Reprsentation
        top_feature_terms = [t['term'] for t in target_terms[:10]]
        matrix_representation = []
        
        row_target = {
            'title': f'Keyword: "{keyword}"',
            'genre': '-',
            'weights': []
        }
        for term in top_feature_terms:
            term_idx = self.vocab_index.get(term)
            weight = keyword_vec.get(term_idx, 0) if term_idx is not None else 0
            row_target['weights'].append(weight)
        matrix_representation.append(row_target)
        
        for sim in top_similarities:
            b_idx = self.book_ids.index(sim['book_id'])
            b_vec = self.tfidf_matrix[b_idx]
            row_sim = {
                'title': sim['book_title'],
                'genre': sim['book_genre'],
                'weights': []
            }
            for term in top_feature_terms:
                term_idx = self.vocab_index.get(term)
                weight = b_vec.get(term_idx, 0) if term_idx is not None else 0
                row_sim['weights'].append(weight)
            matrix_representation.append(row_sim)
            
        return {
            'target_book': {'title': f'Pencarian: {keyword}', 'genre': ''},
            'target_terms': target_terms,
            'similarities': top_similarities,
            'matrix_features': top_feature_terms,
            'matrix_rows': matrix_representation
        }

    # ===================================================================
    # EVALUASI MODEL
    # ===================================================================
    def evaluate_model(self, top_n=10):
        """
        Melakukan evaluasi model rekomendasi Content-Based Filtering.
        Menguji SELURUH buku dalam dataset (bukan sampling acak) agar hasilnya konsisten.
        Hasil evaluasi di-cache agar tidak dihitung ulang setiap kali halaman dibuka.
        """
        # Kembalikan hasil cache jika sudah pernah dihitung
        if hasattr(self, '_cached_metrics') and self._cached_metrics is not None:
            return self._cached_metrics
            
        if not self.is_trained or not self.tfidf_matrix:
            return None
        
        # Ambil semua data genre sekaligus agar tidak N+1 query yang lambat
        all_books = Book.query.all()
        book_genres = {b.id: (b.genre or "") for b in all_books}
        
        genre_counts = {}
        for g in book_genres.values():
            if g:
                genre_counts[g] = genre_counts.get(g, 0) + 1
        
        total_precision = 0.0
        total_recall = 0.0
        valid_samples = 0
        
        # Evaluasi SELURUH buku (bukan sampling acak)
        for idx in range(len(self.book_ids)):
            target_id = self.book_ids[idx]
            target_genre = book_genres.get(target_id, "")
            
            # Skip jika tidak ada genre atau hanya ada 1 buku di genre ini
            if not target_genre or genre_counts.get(target_genre, 0) <= 1:
                continue
                
            valid_samples += 1
            
            # Hitung similarity untuk buku ini
            target_vec = self.tfidf_matrix[idx]
            sim_scores = []
            for i, vec in enumerate(self.tfidf_matrix):
                if i != idx:
                    score = self._cosine_similarity_pair(target_vec, vec)
                    sim_scores.append((i, score))
                    
            sim_scores = sorted(sim_scores, key=lambda x: x[1], reverse=True)
            top_indices = [i[0] for i in sim_scores[:top_n]]
            top_book_ids = [self.book_ids[i] for i in top_indices]
            
            # Hitung Relevan
            relevant_recommended = sum(1 for bid in top_book_ids if book_genres.get(bid, "") == target_genre)
                    
            # Precision = Relevan yang direkomendasikan / Total yang direkomendasikan
            precision = relevant_recommended / top_n
            
            # Recall = Relevan yang direkomendasikan / Total relevan di dataset
            total_relevant_in_db = genre_counts[target_genre] - 1
            recall = relevant_recommended / total_relevant_in_db if total_relevant_in_db > 0 else 0
            
            total_precision += precision
            total_recall += recall
            
        if valid_samples == 0:
            return None
            
        avg_precision = total_precision / valid_samples
        avg_recall = total_recall / valid_samples
        
        f1_score = 0.0
        if (avg_precision + avg_recall) > 0:
            f1_score = 2 * (avg_precision * avg_recall) / (avg_precision + avg_recall)
            
        avg_accuracy = avg_precision 
        
        self._cached_metrics = {
            "accuracy": avg_accuracy * 100,
            "precision": avg_precision * 100,
            "recall": avg_recall * 100,
            "f1_score": f1_score * 100,
            "samples": valid_samples
        }
        
        return self._cached_metrics

# Singleton instance yang bisa dipanggil dari app.py
recommender = RecommenderSystem()
