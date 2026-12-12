"""API endpoints for inferred dataset relationships."""
# This module-level docstring explains the purpose of the file: defining API routes for relationship inference.

# Import APIRouter to group endpoints, HTTPException to return HTTP errors, and status for standard HTTP status codes
from fastapi import APIRouter, Depends, HTTPException, status

# Import the relationship inference function and its specific custom error class from the backend services
from backend.app.services.relationship_inference import (
    RelationshipInferenceError,
    infer_relationships,
)
from backend.app.api.auth import (
    ownership_id,
    rate_limit_dependency,
    require_auth,
)
from backend.app.services.auth_store import AuthUser
from backend.app.services.dataset_reader import list_datasets
from typing import Annotated

# Initialize a new FastAPI router object. All routes defined with this router will automatically 
# have the URL prefix "/relationships" and be grouped under the "Relationships" tag in the API documentation
router = APIRouter(
    prefix="/relationships",
    tags=["Relationships"],
    dependencies=[
        Depends(require_auth),
        Depends(
            rate_limit_dependency(
                "api",
                limit=120,
                window_seconds=60,
            )
        ),
    ],
)


# Define a GET HTTP endpoint for the root of this router's prefix (i.e., GET /relationships/)
@router.get(
    "/",
    dependencies=[
        Depends(
            rate_limit_dependency(
                "relationship-inference",
                limit=10,
                window_seconds=60,
            )
        )
    ],
)
def get_relationships(
    user: Annotated[AuthUser, Depends(require_auth)],
):
    """Return candidate relationships across stored datasets."""
    try:
        owner_id = ownership_id(user)
        if owner_id is not None:
            owned_ids = [
                item["dataset_id"]
                for item in list_datasets(owner_id=owner_id)
            ]
            result = infer_relationships(dataset_ids=owned_ids)
        else:
            result = infer_relationships()

        # Return a dictionary combining a manual "status" key with all the key-value pairs 
        # returned by the `infer_relationships()` function (using the ** unpacking operator)
        return {
            "status": "success",
            **result,
        }

    # Catch the specific exception raised if the relationship inference process fails
    except RelationshipInferenceError as exc:
        # Wrap the backend exception in a FastAPI HTTPException so the API client receives 
        # a proper 500 Internal Server Error response, along with the error details
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not infer dataset relationships.",
        ) from exc