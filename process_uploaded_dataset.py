import pandas as pd
import re
import os
from app import app
from models import db, Book

def process_dataset(filepath):
    print(f"Membaca dataset dari: {filepath}")
    if not os.path.exists(filepath):
        print("File tidak ditemukan!")
        return

    try:
        # Load excel file
        df = pd.read_excel(filepath)
        
        count = 0
        with app.app_context():
            for index, row in df.iterrows():
                title = row.get('Judul')
                
                if pd.isna(title):
                    continue
                    
                # Clean rating
                rating_raw = str(row.get('Rating', ''))
                rating_match = re.search(r'([\d,.]+)', rating_raw)
                avg_rating = 0.0
                if rating_match:
                    try:
                        avg_rating = float(rating_match.group(1).replace(',', '.'))
                    except ValueError:
                        avg_rating = 0.0
                
                # Format genre
                keyword = str(row.get('Keyword', '')).title().replace('Novel ', '')
                if pd.isna(row.get('Keyword')):
                    keyword = 'Lainnya'
                
                price = str(row.get('Harga', 'Gratis'))
                if pd.isna(row.get('Harga')):
                    price = 'Gratis'
                    
                author = str(row.get('Penulis', ''))
                if pd.isna(row.get('Penulis')) or author == '-':
                    author = 'Unknown Author'
                
                # Insert or update
                book = Book.query.filter_by(title=str(title)).first()
                if not book:
                    book = Book(
                        title=str(title),
                        author=author,
                        genre=keyword,
                        price=price,
                        average_rating=avg_rating,
                        book_url=str(row.get('URL', '')),
                        image_url_l=str(row.get('Thumbnail_URL', '')),
                        thumbnail_local=str(row.get('Thumbnail_Lokal', ''))
                    )
                    db.session.add(book)
                    count += 1

            db.session.commit()
            print(f"Selesai! {count} buku berhasil diproses dan disimpan ke database.")

    except Exception as e:
        print(f"Terjadi kesalahan: {str(e)}")

if __name__ == '__main__':
    file_path = os.path.join('uploads', 'Google_Books_Bulk_48kw_20260417_154054.xlsx')
    process_dataset(file_path)
