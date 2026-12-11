from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.beneficiary import Beneficiary
from app.models.split_rule import SplitRule
from app.models.split_run import SplitAllocation, SplitRun
from app.models.wallet import Wallet
from app.models.wallet_funding import WalletFunding
from app.services.ledger import get_account_balance, post_entry
from app.services.ledger_accounts import get_or_create_beneficiary_payouts_account
from app.services.split_engine import Rule, plan_split


def run_split(funding_id: UUID, db: Session) -> SplitRun:
    try:
        # 1. Lock and retrieve the funding record.
        funding = db.scalar(
            select(WalletFunding)
            .where(WalletFunding.id == funding_id)
            .with_for_update()
        )

        if funding is None:
            raise ValueError("Funding record not found")

        # 2. Prevent duplicate split runs.
        existing_run = db.scalar(
            select(SplitRun).where(SplitRun.funding_id == funding.id)
        )

        if existing_run is not None:
            db.commit()
            return existing_run

        # 3. Only successfully paid funding can be split.
        if funding.status != "PAID":
            raise ValueError("Funding must be PAID before running a split")

        if funding.currency != "NGN":
            raise ValueError("Only NGN funding can be split")

        # 4. Lock and validate the wallet.
        wallet = db.scalar(
            select(Wallet).where(Wallet.id == funding.wallet_id).with_for_update()
        )

        if wallet is None:
            raise ValueError("Wallet not found")

        if wallet.status != "ACTIVE":
            raise ValueError("Wallet is not active")

        if wallet.currency != "NGN":
            raise ValueError("Only NGN wallets can be split")

        # 5. Calculate the available balance.
        wallet_balance = get_account_balance(
            db,
            wallet.ledger_account_id,
        )

        available = min(
            funding.amount_kobo,
            max(wallet_balance, 0),
        )

        # 6. Lock and retrieve the user's active split rules.
        split_rules = db.scalars(
            select(SplitRule)
            .where(
                SplitRule.user_id == wallet.user_id,
                SplitRule.is_active.is_(True),
            )
            .order_by(
                SplitRule.priority,
                SplitRule.created_at,
                SplitRule.id,
            )
            .with_for_update()
        ).all()

        # 7. Retrieve and validate the beneficiaries.
        beneficiary_ids = {rule.beneficiary_id for rule in split_rules}

        beneficiaries = {}

        if beneficiary_ids:
            beneficiary_records = db.scalars(
                select(Beneficiary)
                .where(
                    Beneficiary.id.in_(beneficiary_ids),
                    Beneficiary.user_id == wallet.user_id,
                )
                .with_for_update()
            ).all()

            beneficiaries = {
                beneficiary.id: beneficiary for beneficiary in beneficiary_records
            }

        for rule in split_rules:
            beneficiary = beneficiaries.get(rule.beneficiary_id)

            if beneficiary is None:
                raise ValueError(f"Beneficiary for split rule {rule.id} was not found")

            if beneficiary.status != "ACTIVE":
                raise ValueError(f"Beneficiary {beneficiary.id} is not active")

        # 8. Convert database rules into split-engine rules.
        engine_rules = [
            Rule(
                id=str(rule.id),
                method=rule.method,
                value=rule.value,
                priority=rule.priority,
                created_at=index,
            )
            for index, rule in enumerate(split_rules)
        ]

        # 9. Calculate the allocation plan.
        allocations, remaining = plan_split(
            salary=funding.amount_kobo,
            available=available,
            rules=engine_rules,
        )

        total_allocated = sum(allocation.allocated for allocation in allocations)

        # 10. Create the split run.
        split_run = SplitRun(
            funding_id=funding.id,
            wallet_id=wallet.id,
            amount_kobo=funding.amount_kobo,
            allocated_kobo=total_allocated,
            remaining_kobo=funding.amount_kobo - total_allocated,
            status="COMPLETED",
        )

        db.add(split_run)
        db.flush()

        # 11. Persist every allocation, including skipped rules.
        rules_by_id = {str(rule.id): rule for rule in split_rules}

        for allocation in allocations:
            rule = rules_by_id[allocation.rule_id]
            beneficiary = beneficiaries[rule.beneficiary_id]

            db.add(
                SplitAllocation(
                    split_run_id=split_run.id,
                    split_rule_id=rule.id,
                    beneficiary_id=beneficiary.id,
                    account_name=beneficiary.account_name,
                    account_number=beneficiary.account_number,
                    bank_code=beneficiary.bank_code,
                    bank_name=beneficiary.bank_name,
                    requested_kobo=allocation.requested,
                    allocated_kobo=allocation.allocated,
                    skip_reason=allocation.skip_reason,
                )
            )

        # 12. Move allocated funds into pending payouts.
        if total_allocated > 0:
            payout_account = get_or_create_beneficiary_payouts_account(db)

            journal_entry = post_entry(
                db,
                reference=f"SPLIT_RUN:{funding.payment_reference}",
                description=(
                    f"Split allocation for funding {funding.payment_reference}"
                ),
                postings=[
                    {
                        "account_id": wallet.ledger_account_id,
                        "entry_type": "DEBIT",
                        "amount_kobo": total_allocated,
                    },
                    {
                        "account_id": payout_account.id,
                        "entry_type": "CREDIT",
                        "amount_kobo": total_allocated,
                    },
                ],
                commit=False,
            )

            split_run.journal_entry_id = journal_entry.id

        # 13. Commit the entire operation atomically.
        db.commit()
        db.refresh(split_run)

        return split_run

    except Exception:
        db.rollback()
        raise
