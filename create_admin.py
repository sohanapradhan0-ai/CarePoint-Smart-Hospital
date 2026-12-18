
from getpass import getpass

import mysql.connector
from mysql.connector import IntegrityError
from werkzeug.security import generate_password_hash

config = {
    "host": "localhost",
    "user": "root",
    "password": getpass("Enter MySQL root password: "),
    "database": "smart_hospital"
}

name = input("Admin full name: ").strip()
email = input("Admin email: ").strip().lower()
password = getpass("Create admin password (minimum 8 characters): ")

if not name or not email or len(password) < 8:
    raise SystemExit("Enter valid details and a password of at least 8 characters.")

conn = mysql.connector.connect(**config)
cur = conn.cursor()

try:
    cur.execute("""
        INSERT INTO users (full_name, email, password_hash, role)
        VALUES (%s, %s, %s, 'admin')
    """, (name, email, generate_password_hash(password)))

    conn.commit()
    print("Admin created successfully!")
    print("Open http://127.0.0.1:5000/login to log in.")

except IntegrityError:
    conn.rollback()
    print("This email is already registered.")

finally:
    cur.close()
    conn.close()
