"""Message types mite_recorder handles, which data creation journeys send."""

# ctx.send(DATA_CREATED, name="users", data={...}) appends data to users.msgpack
DATA_CREATED = "data_created"
# ctx.send(PURGE_DATA, name="users") deletes users.msgpack
PURGE_DATA = "purge_data"
