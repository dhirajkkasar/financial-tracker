import logging
from contextlib import contextmanager
from datetime import date
from typing import Optional

from app.engine.goal_projection import project
from app.middleware.error_handler import NotFoundError, ValidationError
from app.models.goal import GoalAllocation
from app.repositories.unit_of_work import IUnitOfWorkFactory
from app.schemas.goal import (
    GoalCreate, GoalUpdate, GoalResponse,
    GoalAllocationCreate, GoalAllocationUpdate,
    GoalAllocationWithAsset, GoalProjectionResponse, HoldingShares,
)
from app.services.returns.portfolio_returns_service import PortfolioReturnsService

logger = logging.getLogger(__name__)


_PAISE = ("target_amount_inr", "monthly_contribution_inr")


def _counting(goal) -> list[GoalAllocation]:
    """Shares of closed holdings stay stored, for a holding that is reopened, but count towards nothing."""
    return [a for a in goal.allocations if a.asset.is_active]


def _refuse_closed(asset) -> None:
    if not asset.is_active:
        raise ValidationError(f"{asset.name} is closed, so it cannot count towards a goal.")


class GoalService:
    def __init__(self, uow_factory: IUnitOfWorkFactory, returns_service: PortfolioReturnsService,
                 read_factory: Optional[IUnitOfWorkFactory] = None):
        self._uow_factory = uow_factory
        self._read_factory = read_factory
        self._returns_service = returns_service

    @contextmanager
    def _reading(self):
        """The goals, and the returns of their holdings from the same reading."""
        if self._read_factory is None:
            with self._uow_factory() as uow:
                yield uow, self._returns_service
        else:
            with self._read_factory() as reader:
                yield reader, self._returns_service.reading_from(reader)

    def _validate_pct(self, pct: int):
        if pct <= 0 or pct > 100 or pct % 10 != 0:
            raise ValidationError(
                f"allocation_pct must be a positive multiple of 10 (10–100), got {pct}"
            )

    def _sum_allocations(self, uow, asset_id: int, exclude_allocation_id: int | None = None) -> int:
        allocs = uow.goals.list_allocations_for_asset(asset_id)
        return sum(
            a.allocation_pct for a in allocs
            if exclude_allocation_id is None or a.id != exclude_allocation_id
        )

    def _build_goal_response(self, goal, returns: PortfolioReturnsService) -> GoalResponse:
        allocs_out: list[GoalAllocationWithAsset] = []
        total_current = 0.0

        for alloc in _counting(goal):
            asset = alloc.asset
            try:
                ret = returns.get_asset_returns(alloc.asset_id)
                cv = ret.get("current_value") or 0.0
            except Exception:
                cv = 0.0

            value_toward = cv * alloc.allocation_pct / 100.0
            total_current += value_toward

            allocs_out.append(GoalAllocationWithAsset(
                id=alloc.id,
                goal_id=alloc.goal_id,
                asset_id=alloc.asset_id,
                asset_name=asset.name,
                asset_type=asset.asset_type.value,
                allocation_pct=alloc.allocation_pct,
                current_value_inr=cv,
                value_toward_goal=value_toward,
            ))

        target = goal.target_amount_inr / 100.0
        remaining = max(0.0, target - total_current)
        progress_pct = min(100.0, (total_current / target * 100.0) if target > 0 else 0.0)

        return GoalResponse(
            id=goal.id,
            name=goal.name,
            target_amount_inr=target,
            target_date=goal.target_date,
            notes=goal.notes,
            created_at=goal.created_at,
            current_value_inr=round(total_current, 2),
            remaining_inr=round(remaining, 2),
            progress_pct=round(progress_pct, 2),
            monthly_contribution_inr=goal.monthly_contribution_inr / 100.0,
            assumed_return_pct=goal.assumed_return_pct,
            projection=self._projection(goal, total_current),
            allocations=allocs_out,
        )

    @staticmethod
    def _projection(goal, current: float, monthly: Optional[float] = None,
                    return_pct: Optional[float] = None) -> GoalProjectionResponse:
        p = project(
            current=current,
            monthly=goal.monthly_contribution_inr / 100.0 if monthly is None else monthly,
            return_pct=goal.assumed_return_pct if return_pct is None else return_pct,
            target=goal.target_amount_inr / 100.0, target_date=goal.target_date, today=date.today(),
        )
        return GoalProjectionResponse(
            projected_inr=round(p.projected, 2), status=p.status,
            extra_monthly_inr=None if p.extra_monthly is None else round(p.extra_monthly, 2),
        )

    def try_projection(self, goal_id: int, monthly: float, return_pct: float) -> GoalProjectionResponse:
        """The projection with other numbers. Saves nothing."""
        with self._reading() as (uow, returns):
            goal = uow.goals.get_by_id(goal_id)
            if not goal:
                raise NotFoundError(f"Goal {goal_id} not found")
            return self._projection(goal, self._build_goal_response(goal, returns).current_value_inr, monthly, return_pct)

    def list_goals(self) -> list[GoalResponse]:
        with self._reading() as (uow, returns):
            goals = uow.goals.list_all()
            return [self._build_goal_response(g, returns) for g in goals]

    def create_goal(self, body: GoalCreate) -> GoalResponse:
        with self._uow_factory() as uow:
            data = body.model_dump()
            for field in _PAISE:
                data[field] = round(data[field] * 100)
            goal = uow.goals.create(**data)
            return self._build_goal_response(goal, self._returns_service)

    def get_goal(self, goal_id: int) -> GoalResponse:
        with self._reading() as (uow, returns):
            goal = uow.goals.get_by_id(goal_id)
            if not goal:
                raise NotFoundError(f"Goal {goal_id} not found")
            return self._build_goal_response(goal, returns)

    def update_goal(self, goal_id: int, body: GoalUpdate) -> GoalResponse:
        with self._uow_factory() as uow:
            goal = uow.goals.get_by_id(goal_id)
            if not goal:
                raise NotFoundError(f"Goal {goal_id} not found")
            update_data = body.model_dump(exclude_none=True)
            for field in _PAISE:
                if field in update_data:
                    update_data[field] = round(update_data[field] * 100)
            goal = uow.goals.update(goal, **update_data)
            return self._build_goal_response(goal, self._returns_service)

    def delete_goal(self, goal_id: int) -> None:
        with self._uow_factory() as uow:
            goal = uow.goals.get_by_id(goal_id)
            if not goal:
                raise NotFoundError(f"Goal {goal_id} not found")
            shared = [a.asset.name for a in _counting(goal) if self._sum_allocations(uow, a.asset_id, exclude_allocation_id=a.id)]
            if shared:
                raise ValidationError(
                    f"{shared[0]}{f' and {len(shared) - 1} more' if len(shared) > 1 else ''} also counts towards another "
                    "goal. Assign it in full to the goals that stay (Goals, Assign holdings), then delete this one."
                )
            for closed in (a.asset_id for a in list(goal.allocations) if not a.asset.is_active):
                for other in uow.goals.list_allocations_for_asset(closed):
                    if other.goal_id != goal_id:        # reopened, it must not be left with part of its shares
                        uow.goals.delete_allocation(other)
            uow.goals.delete(goal)

    def share_out(self, holdings: list[HoldingShares]) -> list[GoalResponse]:
        """Replace the shares of the holdings given, all or none of them. The others keep theirs."""
        with self._uow_factory() as uow:
            goals = {g.id for g in uow.goals.list_all()}
            for h in holdings:
                asset = uow.assets.get_by_id(h.asset_id)
                if not asset:
                    raise NotFoundError(f"Asset {h.asset_id} not found")
                shares = {goal: pct for goal, pct in h.shares.items() if pct}
                if shares:
                    _refuse_closed(asset)
                unknown = set(shares) - goals
                if unknown:
                    raise NotFoundError(f"Goal {min(unknown)} not found")
                if any(pct < 0 or pct > 100 or pct % 10 for pct in shares.values()):
                    raise ValidationError(f"{asset.name}: shares go in steps of 10, from 0 to 100%.")
                if shares and sum(shares.values()) != 100:
                    raise ValidationError(f"{asset.name}: the shares add up to {sum(shares.values())}%. "
                                          "They need to add up to 100%, or to nothing.")
                stored = {a.goal_id: a for a in uow.goals.list_allocations_for_asset(h.asset_id)}
                for goal_id, alloc in stored.items():
                    if goal_id not in shares:
                        uow.goals.delete_allocation(alloc)
                for goal_id, pct in shares.items():
                    if goal_id in stored:
                        uow.goals.update_allocation(stored[goal_id], pct)
                    else:
                        uow.goals.create_allocation(goal_id=goal_id, asset_id=h.asset_id, allocation_pct=pct)
        return self.list_goals()

    def list_allocations(self, goal_id: int) -> list[GoalAllocation]:
        with self._uow_factory() as uow:
            goal = uow.goals.get_by_id(goal_id)
            if not goal:
                raise NotFoundError(f"Goal {goal_id} not found")
            return _counting(goal)

    def add_allocation(self, goal_id: int, body: GoalAllocationCreate) -> GoalAllocation:
        with self._uow_factory() as uow:
            if not uow.goals.get_by_id(goal_id):
                raise NotFoundError(f"Goal {goal_id} not found")
            asset = uow.assets.get_by_id(body.asset_id)
            if not asset:
                raise NotFoundError(f"Asset {body.asset_id} not found")
            _refuse_closed(asset)
            self._validate_pct(body.allocation_pct)
            current = self._sum_allocations(uow, body.asset_id)
            if current + body.allocation_pct > 100:
                raise ValidationError(
                    f"Allocation for asset {body.asset_id} would exceed 100% "
                    f"(current={current}%, adding={body.allocation_pct}%)"
                )
            return uow.goals.create_allocation(
                goal_id=goal_id,
                asset_id=body.asset_id,
                allocation_pct=body.allocation_pct,
            )

    def update_allocation(
        self, goal_id: int, allocation_id: int, body: GoalAllocationUpdate
    ) -> GoalAllocation:
        with self._uow_factory() as uow:
            if not uow.goals.get_by_id(goal_id):
                raise NotFoundError(f"Goal {goal_id} not found")
            alloc = uow.goals.get_allocation(allocation_id)
            if not alloc or alloc.goal_id != goal_id:
                raise NotFoundError(f"Allocation {allocation_id} not found")
            self._validate_pct(body.allocation_pct)
            others = self._sum_allocations(uow, alloc.asset_id, exclude_allocation_id=allocation_id)
            projected = others + body.allocation_pct
            if projected != 0 and projected != 100:
                raise ValidationError(
                    f"Allocations for asset {alloc.asset_id} must sum to exactly 100% or 0% "
                    f"(would be {projected}% after change)."
                )
            return uow.goals.update_allocation(alloc, body.allocation_pct)

    def delete_allocation(self, goal_id: int, allocation_id: int) -> None:
        with self._uow_factory() as uow:
            if not uow.goals.get_by_id(goal_id):
                raise NotFoundError(f"Goal {goal_id} not found")
            alloc = uow.goals.get_allocation(allocation_id)
            if not alloc or alloc.goal_id != goal_id:
                raise NotFoundError(f"Allocation {allocation_id} not found")
            total = self._sum_allocations(uow, alloc.asset_id, exclude_allocation_id=allocation_id)
            if total != 0 and total != 100:
                raise ValidationError(
                    f"Allocations for asset {alloc.asset_id} must sum to exactly 100% or 0% "
                    f"(got {total}% after change). Adjust other goal allocations first."
                )
            uow.goals.delete_allocation(alloc)
