"""
One-shot database seeding script.

Usage:
    python -m scripts.seed_db

Seeds:
  - One SUPER_ADMIN user
  - One ADMIN user
  - Three built-in assessment instruments (PCL-5, PHQ-9, GAD-7)
"""
import asyncio
import hashlib
import hmac
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.encryption import encrypt_field
from app.core.security import hash_password
from app.models import Base, User
from app.models.assessment import Assessment, Question, ScoringRule
from app.services.assessment_engine import INSTRUMENTS

settings = get_settings()


def email_hash(email: str) -> str:
    return hmac.new(
        settings.SECRET_KEY.encode(), email.lower().encode(), hashlib.sha256
    ).hexdigest()


async def seed() -> None:
    engine = create_async_engine(str(settings.DATABASE_URL), echo=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    Session = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with Session() as db:
        async with db.begin():
            # Super admin
            sa_hash = email_hash("superadmin@mhms.ug")
            exists = (await db.execute(select(User).where(User.email_hash == sa_hash))).scalar_one_or_none()
            if not exists:
                db.add(User(
                    role="super_admin",
                    email_hash=sa_hash,
                    email_enc=encrypt_field("superadmin@mhms.ug"),
                    full_name_enc=encrypt_field("System Administrator"),
                    password_hash=hash_password("Admin@12345!"),
                ))
                print("Created super_admin user")

            # Seed instruments
            for spec in INSTRUMENTS:
                exists = (await db.execute(
                    select(Assessment).where(Assessment.code == spec["code"])
                )).scalar_one_or_none()
                if exists:
                    continue
                assessment = Assessment(
                    name=spec["name"], code=spec["code"], category=spec["category"],
                    description=spec.get("description"), version=spec.get("version", "1.0"),
                    instructions=spec.get("instructions"),
                )
                db.add(assessment)
                await db.flush()
                for q in spec["questions"]:
                    db.add(Question(assessment_id=assessment.id, **{
                        k: v for k, v in q.items() if k != "options"
                    }, options=q.get("options")))
                for r in spec["scoring_rules"]:
                    db.add(ScoringRule(assessment_id=assessment.id, **r))
                print(f"Seeded instrument: {spec['code']}")

    await engine.dispose()
    print("Seeding complete.")


if __name__ == "__main__":
    asyncio.run(seed())
