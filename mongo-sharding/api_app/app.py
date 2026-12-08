from asyncio import gather
import logging
import logging.config
import os
from typing import List, Optional

import motor.motor_asyncio
from bson import ObjectId
from fastapi import Body, FastAPI, HTTPException, status
from logmiddleware import RouterLoggingMiddleware, logging_config
from pydantic import BaseModel, Field
from pydantic.functional_validators import BeforeValidator
from typing_extensions import Annotated

logging.config.dictConfig(logging_config)
logger = logging.getLogger(__name__)

app = FastAPI()
app.add_middleware(
    RouterLoggingMiddleware,
    logger=logger,
)

DATABASE_NAME = os.environ["MONGODB_DATABASE_NAME"]
COLLECTION_NAME = os.getenv("MONGODB_COLLECTION_NAME", "helloDoc")
clients = {
    name: motor.motor_asyncio.AsyncIOMotorClient(
        os.environ[f"MONGODB_{name.upper()}_URL"], directConnection=True
    )
    for name in ("shard1", "shard2")
}
databases = {name: client[DATABASE_NAME] for name, client in clients.items()}

PyObjectId = Annotated[str, BeforeValidator(str)]
UserId = Annotated[int, Field(strict=True, ge=-(2**63), lt=2**63)] | str


class UserModel(BaseModel):
    id: Optional[PyObjectId] = Field(alias="_id", default=None)
    userId: UserId | None = None
    age: int
    name: str


class UserCollection(BaseModel):
    users: List[UserModel]


def shard_collections(collection_name: str):
    return [db.get_collection(collection_name) for db in databases.values()]


async def count_documents(collection_name: str) -> int:
    return sum(await gather(*(
        collection.count_documents({}) for collection in shard_collections(collection_name)
    )))


@app.get("/")
async def root():
    shard_collection_names = await gather(*(db.list_collection_names() for db in databases.values()))
    names = sorted({name for shard_names in shard_collection_names for name in shard_names})
    counts = await gather(*(count_documents(name) for name in names))
    shards = {}
    for name, client in clients.items():
        if address := client.address:
            host, port = address
            shards[name] = f"{host}:{port}"

    return {
        "mongo_topology_type": "Single",
        "mongo_replicaset_name": None,
        "mongo_db": DATABASE_NAME,
        "read_preference": str(clients["shard1"].client_options.read_preference),
        "mongo_nodes": set().union(*(client.nodes for client in clients.values())),
        "mongo_primary_host": None,
        "mongo_secondary_hosts": [],
        "mongo_is_primary": all(client.is_primary for client in clients.values()),
        "mongo_is_mongos": False,
        "collections": {name: {"documents_count": count} for name, count in zip(names, counts)},
        "shards": shards,
        "cache_enabled": False,
        "status": "OK",
    }


@app.get("/{collection_name}/count")
async def collection_count(collection_name: str):
    items_count = await count_documents(collection_name)
    return {"status": "OK", "mongo_db": DATABASE_NAME, "items_count": items_count}


@app.get(
    "/{collection_name}/users",
    response_description="List all users",
    response_model=UserCollection,
    response_model_by_alias=False,
)
async def list_users(collection_name: str):
    """
    List all of the user data in the database.
    The response is unpaginated and limited to 1000 results.
    """
    users = []
    for collection in shard_collections(collection_name):
        users.extend(await collection.find().to_list(1000 - len(users)))
        if len(users) == 1000:
            break
    return UserCollection(users=users)


@app.get(
    "/{collection_name}/users/{name}",
    response_description="Get a single user",
    response_model=UserModel,
    response_model_by_alias=False,
)
async def show_user(collection_name: str, name: str):
    """
    Get the record for a specific user, looked up by `name`.
    """

    for collection in shard_collections(collection_name):
        if (user := await collection.find_one({"name": name})) is not None:
            return user

    raise HTTPException(status_code=404, detail=f"User {name} not found")


@app.post(
    "/{collection_name}/users",
    response_description="Add new user",
    response_model=UserModel,
    status_code=status.HTTP_201_CREATED,
    response_model_by_alias=False,
)
async def create_user(collection_name: str, user: UserModel = Body(...)):
    if collection_name != COLLECTION_NAME:
        raise HTTPException(status_code=404, detail="Collection is not configured for writes")

    document = user.model_dump(exclude={"id"})
    document["_id"] = ObjectId()
    if document["userId"] is None:
        document["userId"] = str(document["_id"])

    [route] = await databases["shard1"].aggregate([
        {"$documents": {"$literal": [{"userId": document["userId"]}]}},
        {"$project": {"bucket": {"$abs": {"$mod": [{"$toHashedIndexKey": "$userId"}, 2]}}}},
    ]).to_list(1)
    bucket = route["bucket"]
    document["bucket"] = bucket
    await databases[f"shard{bucket + 1}"][COLLECTION_NAME].insert_one(document)
    return document
