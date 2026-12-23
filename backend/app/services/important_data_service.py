import json
from typing import Optional
from app.engine.family_info import Card, Holding, missing_cards
from app.middleware.error_handler import NotFoundError
from app.models.important_data import ImportantDataCategory
from app.repositories.unit_of_work import IUnitOfWorkFactory
from app.schemas.important_data import ImportantDataCreate, ImportantDataUpdate, ImportantDataResponse, MissingCardResponse


class ImportantDataService:
    def __init__(self, uow_factory: IUnitOfWorkFactory):
        self._uow_factory = uow_factory

    def list_all(self, category: Optional[ImportantDataCategory] = None, member_ids: Optional[list[int]] = None) -> list[ImportantDataResponse]:
        with self._uow_factory() as uow:
            items = uow.important_data.list_all(category=category, member_ids=member_ids)
            return [ImportantDataResponse.from_orm_convert(i) for i in items]

    def gaps(self) -> list[MissingCardResponse]:
        """Active holdings that no card mentions, so a list meant to be complete can be completed."""
        with self._uow_factory() as uow:
            holdings = []
            for asset in uow.assets.list(active=True):
                fd = uow.fd.get_by_asset_id(asset.id)
                holdings.append(Holding(asset.member_id, asset.asset_type.value, asset.name, asset.identifier,
                                        fd.bank if fd else None))
            cards = [Card(i.member_id, i.category.value, " ".join(filter(None, (i.label, i.fields_json, i.notes))))
                     for i in uow.important_data.list_all()]
            return [MissingCardResponse.model_validate(m) for m in missing_cards(holdings, cards)]

    @staticmethod
    def _require_member(uow, member_id: Optional[int]) -> None:
        if member_id is not None and not uow.members.get_by_id(member_id):
            raise NotFoundError(f"Member {member_id} not found")

    def create(self, body: ImportantDataCreate) -> ImportantDataResponse:
        with self._uow_factory() as uow:
            self._require_member(uow, body.member_id)
            data = body.model_dump()
            fields = data.pop("fields", None)
            data["fields_json"] = json.dumps(fields) if fields is not None else None
            obj = uow.important_data.create(**data)
            return ImportantDataResponse.from_orm_convert(obj)

    def get_by_id(self, item_id: int) -> ImportantDataResponse:
        with self._uow_factory() as uow:
            obj = uow.important_data.get_by_id(item_id)
            if not obj:
                raise NotFoundError(f"ImportantData {item_id} not found")
            return ImportantDataResponse.from_orm_convert(obj)

    def update(self, item_id: int, body: ImportantDataUpdate) -> ImportantDataResponse:
        with self._uow_factory() as uow:
            obj = uow.important_data.get_by_id(item_id)
            if not obj:
                raise NotFoundError(f"ImportantData {item_id} not found")
            self._require_member(uow, body.member_id)
            update_data = body.model_dump(exclude_unset=True)
            if "fields" in update_data:
                fields = update_data.pop("fields")
                update_data["fields_json"] = json.dumps(fields) if fields is not None else None
            uow.important_data.update(obj, **update_data)
            return ImportantDataResponse.from_orm_convert(obj)

    def delete(self, item_id: int) -> None:
        with self._uow_factory() as uow:
            obj = uow.important_data.get_by_id(item_id)
            if not obj:
                raise NotFoundError(f"ImportantData {item_id} not found")
            uow.important_data.delete(obj)
