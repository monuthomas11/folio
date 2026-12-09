from __future__ import annotations

from decimal import Decimal

from sqlalchemy.orm import Session

from .. import models

ZERO = Decimal("0")


def decimal_value(value: object) -> Decimal:
    return Decimal(str(value))


def ensure_lots(db: Session, holding: models.Holding) -> list[models.HoldingLot]:
    if holding.lots:
        return list(holding.lots)
    quantity = decimal_value(holding.quantity)
    if quantity <= ZERO:
        return []
    holding.lots.append(
        models.HoldingLot(
            user_id=holding.user_id,
            quantity=quantity,
            price=decimal_value(holding.avg_buy_price),
        )
    )
    db.flush()
    return list(holding.lots)


def recompute_position(holding: models.Holding) -> Decimal:
    total_quantity = sum(
        (decimal_value(lot.quantity) for lot in holding.lots), ZERO
    )
    if total_quantity <= ZERO:
        holding.quantity = ZERO
        return ZERO
    total_cost = sum(
        (decimal_value(lot.quantity) * decimal_value(lot.price) for lot in holding.lots),
        ZERO,
    )
    holding.quantity = total_quantity
    holding.avg_buy_price = total_cost / total_quantity
    return total_quantity


def record_purchase(
    db: Session, holding: models.Holding, quantity: Decimal, price: Decimal
) -> None:
    ensure_lots(db, holding)
    holding.lots.append(
        models.HoldingLot(
            user_id=holding.user_id,
            quantity=quantity,
            price=price,
        )
    )
    db.flush()
    recompute_position(holding)


def seed_initial_lot(
    holding: models.Holding, quantity: Decimal, price: Decimal
) -> None:
    holding.lots.append(
        models.HoldingLot(
            user_id=holding.user_id,
            quantity=quantity,
            price=price,
        )
    )


def consume_fifo(
    db: Session, holding: models.Holding, quantity: Decimal
) -> Decimal:
    lots = ensure_lots(db, holding)
    remaining = quantity
    cost_basis = ZERO
    for lot in list(lots):
        if remaining <= ZERO:
            break
        lot_quantity = decimal_value(lot.quantity)
        taken = min(lot_quantity, remaining)
        cost_basis += taken * decimal_value(lot.price)
        remaining -= taken
        if taken == lot_quantity:
            holding.lots.remove(lot)
        else:
            lot.quantity = lot_quantity - taken
    db.flush()
    return cost_basis


def replace_with_single_lot(
    holding: models.Holding, quantity: Decimal, price: Decimal
) -> None:
    for lot in list(holding.lots):
        holding.lots.remove(lot)
    if quantity > ZERO:
        seed_initial_lot(holding, quantity, price)