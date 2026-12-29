# Local MongoDB Replica-Set Integration Testing (Disposable)

This environment is strictly for **local, disposable** integration testing of
multi-document transactions, concurrency, worker leases, and schema v6
validators. Never point these tests at MongoDB Atlas or a shared database.

## Missing software on this machine

The following tools were not found locally:

- **Docker** (`docker` not on `PATH`)
- **MongoDB Community Server** (`mongod` not on `PATH`, `C:\Program Files\MongoDB` absent)
- **MongoDB Shell** (`mongosh` not on `PATH`)

## Installation requirements (choose one)

### Option A: Docker Desktop (recommended)

1. Install Docker Desktop for Windows (with WSL 2 backend):
   `https://www.docker.com/products/docker-desktop/`
2. Start the disposable replica set bound to loopback only:

   ```powershell
   docker compose -f docker-compose.local-rs.yml up -d --wait
   ```

3. Run the opt-in integration suite:

   ```powershell
   $env:OPV_RUN_LOCAL_RS_TEST="true"
   $env:OPV_LOCAL_RS_URI="mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true"
   .\.venv\Scripts\python.exe -m pytest tests/integration/test_local_replica_set.py -v
   ```

4. Tear down (data is stored in `tmpfs` and discarded automatically):

   ```powershell
   docker compose -f docker-compose.local-rs.yml down
   ```

### Option B: Native MongoDB Community Server 8.x

1. Install MongoDB Community Server 8.x and MongoDB Shell (`mongosh`) for Windows:
   - `https://www.mongodb.com/try/download/community`
   - `https://www.mongodb.com/try/download/shell`
2. Start a disposable single-node replica set in a temporary folder:

   ```powershell
   New-Item -ItemType Directory -Force "$env:TEMP\opv-rs-data" | Out-Null
   mongod --replSet rs0 --dbpath "$env:TEMP\opv-rs-data" --bind_ip 127.0.0.1 --port 27017
   ```

3. In a second terminal, initiate the replica set once:

   ```powershell
   mongosh --host 127.0.0.1 --port 27017 --eval "rs.initiate({_id:'rs0',members:[{_id:0,host:'127.0.0.1:27017'}]})"
   ```

4. Run the integration tests with the same environment variables as Option A.
5. Stop `mongod` with Ctrl+C and remove `"$env:TEMP\opv-rs-data"`.

## Safety guardrails

`tests/integration/test_local_replica_set.py` refuses to run unless:

- `OPV_RUN_LOCAL_RS_TEST=true`
- `OPV_LOCAL_RS_URI` targets `127.0.0.1` or `localhost` only (rejects `mongodb+srv://` and non-loopback hosts)
- Each run creates and drops a unique `opv_local_rs_test_<hex>` database.
