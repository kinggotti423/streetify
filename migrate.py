from app import app, db, write_seed_files, seed_data
with app.app_context():
    db.create_all()
    write_seed_files()
    seed_data()
print("DB ready & seeded.")
