"""Создать или обновить единственного владельца.

Пароль — только из окружения или интерактивного ввода; в базу сохраняется Argon2id-хэш.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from argon2 import PasswordHasher  # noqa: E402
from sqlalchemy import func, or_  # noqa: E402

from app.db import get_session_factory  # noqa: E402
from app.models import User, UserRole  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Создать или обновить единственного владельца ClassMonitor."
    )
    parser.add_argument(
        "--username",
        default=os.environ.get("RADAR_OWNER_USERNAME", "owner"),
        required=False,
    )
    parser.add_argument("--email", default=os.environ.get("RADAR_OWNER_EMAIL"), required=False)
    parser.add_argument("--name", default=os.environ.get("RADAR_OWNER_NAME"), required=False)
    args = parser.parse_args()

    username = (args.username or "").strip()
    email = (args.email or "").strip().lower()
    if not username:
        print("Укажите логин: --username или RADAR_OWNER_USERNAME.")
        return 2
    if len(username) > 64 or any(char.isspace() for char in username):
        print("Логин должен быть не длиннее 64 символов и без пробелов.")
        return 2
    if not email:
        print("Укажите email: --email или RADAR_OWNER_EMAIL.")
        return 2

    password = os.environ.get("RADAR_OWNER_PASSWORD") or getpass.getpass("Пароль владельца: ")
    if not password:
        print("Пароль не задан.")
        return 2

    session = get_session_factory()()
    try:
        owners = session.query(User).filter(User.role == UserRole.OWNER).all()
        if len(owners) > 1:
            print(f"Найдено владельцев: {len(owners)}. Сначала оставьте только одного.")
            return 1
        owner = owners[0] if owners else None

        conflict_query = session.query(User).filter(
            or_(
                func.lower(User.username) == username.lower(),
                func.lower(User.email) == email,
            )
        )
        if owner is not None:
            conflict_query = conflict_query.filter(User.id != owner.id)
        if conflict_query.first() is not None:
            print("Логин или email уже занят другим пользователем.")
            return 1

        password_hash = PasswordHasher().hash(password)
        if owner is None:
            owner = User(
                username=username,
                email=email,
                full_name=args.name or "Владелец",
                password_hash=password_hash,
                role=UserRole.OWNER,
            )
            session.add(owner)
            action = "создан"
        else:
            owner.username = username
            owner.email = email
            if args.name:
                owner.full_name = args.name
            owner.password_hash = password_hash
            owner.is_blocked = False
            owner.blocked_at = None
            action = "обновлён"

        session.commit()
        print(f"Владелец {email} {action} (логин: {username}).")
        return 0
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())