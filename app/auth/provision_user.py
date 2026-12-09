import argparse
import asyncio
from getpass import getpass
import sys

from pydantic import ValidationError

from app.auth.services.auth_service import (
    EmailAlreadyRegisteredError,
    create_user,
)
from app.database.database import SessionLocal
from app.models.user import User, UserRole
from app.schemas.user import UserCreate


async def _create_account(user_data: UserCreate, role: UserRole) -> User:
    async with SessionLocal() as db:
        return await create_user(db, user_data, role)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Provision an Admin or Doctor account.",
    )
    parser.add_argument("--full-name", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument(
        "--role",
        required=True,
        choices=[role.value for role in UserRole],
    )
    args = parser.parse_args(argv)

    password = getpass("Password (12+ characters; use at least 3 character types): ")
    confirmation = getpass("Confirm password: ")
    if password != confirmation:
        parser.error("Passwords do not match")

    try:
        user_data = UserCreate(
            full_name=args.full_name,
            email=args.email,
            password=password,
        )
    except ValidationError:
        parser.error("Account details do not satisfy the required validation rules")

    try:
        user = asyncio.run(
            _create_account(user_data, UserRole(args.role)),
        )
    except EmailAlreadyRegisteredError:
        print("An account with this email already exists.", file=sys.stderr)
        return 1

    print(f"Created {user.role} account {user.email} ({user.id})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
