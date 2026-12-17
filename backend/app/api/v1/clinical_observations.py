from fastapi import APIRouter, HTTPException, Depends, status, Query
from app.core.roles import is_admin, is_health_worker
from typing import List
from uuid import UUID
from app.api.dependencies.connections import get_connection
from app.api.middleware.auth_middleware import auth_middleware
from app.api.middleware.hcp_middleware import verified_hcp_required
from app.models.clinical_model import ClinicalModel
from app.schemas.clinical_observation import CreateObservationRequest, ObservationResponse, RecentObservation

router = APIRouter(prefix="/clinical-observations", tags=["Clinical Observations"])

@router.post("/", response_model=ObservationResponse, status_code=status.HTTP_201_CREATED)
async def create_observation(
    request: CreateObservationRequest,
    conn=Depends(get_connection),
    current_user: dict = Depends(verified_hcp_required),
):
    model = ClinicalModel(conn)
    
    # Verify trial exists
    trial = await model.get_trial_by_id(str(request.trial_id))
    if not trial:
        raise HTTPException(status_code=404, detail="Trial not found")
        
    result = await model.create_observation(
        str(request.trial_id),
        current_user["id"],
        request.model_dump()
    )
    return result

@router.get("/recent", response_model=List[RecentObservation])
async def recent_observations(
    conn=Depends(get_connection),
    current_user: dict = Depends(verified_hcp_required),
):
    """The latest observations this doctor wrote or that were written on trials they manage."""
    return await ClinicalModel(conn).recent_observations(current_user["id"])


@router.get("/trial/{trial_id}", response_model=List[ObservationResponse])
async def get_trial_observations(
    trial_id: UUID,
    conn=Depends(get_connection),
    current_user: dict = Depends(auth_middleware),
):

    if not (is_health_worker(current_user) or is_admin(current_user)):
         raise HTTPException(
            status_code=403, 
            detail="Access restricted to HCPs"
        )
        
    model = ClinicalModel(conn)
    return await model.get_observations(str(trial_id))
