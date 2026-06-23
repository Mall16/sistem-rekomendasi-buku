from app import app
from models import db, User

def seed_users():
    with app.app_context():
        # Buat tabel jika belum ada
        db.create_all()
        
        # Buat Admin
        admin = User.query.filter_by(username='admin').first()
        if not admin:
            admin = User(username='admin', email='admin@example.com', is_admin=True)
            admin.set_password('admin123')
            db.session.add(admin)
            print("Admin user created: username='admin', password='admin123'")
        else:
            print("Admin user already exists.")

        # Buat User biasa
        user1 = User.query.filter_by(username='user').first()
        if not user1:
            user1 = User(username='user', email='user@example.com', is_admin=False)
            user1.set_password('user123')
            db.session.add(user1)
            print("Normal user created: username='user', password='user123'")
        else:
            print("Normal user already exists.")

        db.session.commit()
        print("Database seeding completed.")

if __name__ == '__main__':
    seed_users()
