import json, shutil
from pathlib import Path
from datetime import datetime, timezone
from core.contracts.schemas import Artifact, ModelResult

class RegistryService:
    def __init__(self, output_dir: str | Path = "outputs"):
        self.output_dir=Path(output_dir)

    def register_successful_models(self, *, run_id: str, experiment_id: str, plan_version: int,
                                   results: list[ModelResult], artifacts: list[Artifact]) -> list[dict]:
        registered=[]
        for result in results:
            model_root=self.output_dir/run_id/"registry"/experiment_id/f"version_{plan_version}"/result.model_id
            model_root.mkdir(parents=True,exist_ok=True)
            paths=[]
            missing_artifacts=[]
            for artifact in artifacts:
                if artifact.model_id != result.model_id: continue
                source=Path(artifact.path)
                if not source.is_absolute():
                    source = self.output_dir / experiment_id / source
                if source.is_file():
                    destination=model_root/source.name
                    if source.resolve()!=destination.resolve(): shutil.copy2(source,destination)
                    paths.append(str(destination))
                else:
                    missing_artifacts.append(str(source))
            registered.append({"model_id":result.model_id,"algorithm":result.algorithm,"model_name":result.model_name,
                "plan_version":plan_version,"metrics":result.metrics,"artifact_paths":paths,
                "missing_artifacts":missing_artifacts,
                "registered_at":datetime.now(timezone.utc).isoformat(timespec="seconds")})
        return registered
