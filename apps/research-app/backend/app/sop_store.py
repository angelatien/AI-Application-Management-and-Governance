"""SOP 檔案儲存的 CRUD 層。建構時載入整個目錄;save/delete 直接寫回檔案系統,
下次 reload()(或重新建構)即可讀到持久化結果。模組級 get_store() 是給
main 用的 lazy singleton,測試可用 reset_store() 清掉重建。"""
import json
import logging
import os

from .config import settings
from .sop import SopDefinition, validate_sop_dict

logger = logging.getLogger(__name__)


class SopStore:
    def __init__(self, dir_path: str):
        self.dir_path = dir_path
        self._sops: dict[str, SopDefinition] = {}
        self.reload()

    def reload(self) -> None:
        os.makedirs(self.dir_path, exist_ok=True)
        sops: dict[str, SopDefinition] = {}
        for fn in sorted(os.listdir(self.dir_path)):
            if fn.endswith(".json"):
                path = os.path.join(self.dir_path, fn)
                try:
                    with open(path, encoding="utf-8") as f:
                        raw = json.load(f)
                    sop = validate_sop_dict(raw)
                except (ValueError, json.JSONDecodeError, OSError) as e:
                    logger.warning("略過無效的 SOP 檔 %s: %s", fn, e)
                    continue
                sops[sop.id] = sop
        self._sops = sops

    def list(self) -> list[SopDefinition]:
        return sorted(self._sops.values(), key=lambda s: s.id)

    def get(self, sop_id: str) -> SopDefinition | None:
        return self._sops.get(sop_id)

    def save(self, sop: SopDefinition) -> None:
        path = os.path.join(self.dir_path, f"{sop.id}.json")
        tmp_path = path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(sop.to_raw(), f, ensure_ascii=False, indent=1)
        os.replace(tmp_path, path)
        self._sops[sop.id] = sop

    def delete(self, sop_id: str) -> bool:
        path = os.path.join(self.dir_path, f"{sop_id}.json")
        try:
            os.remove(path)
        except FileNotFoundError:
            return False
        self._sops.pop(sop_id, None)
        return True


_store: SopStore | None = None


def get_store() -> SopStore:
    global _store
    if _store is None:
        _store = SopStore(settings.sops_dir)
    return _store


def reset_store() -> None:
    global _store
    _store = None
