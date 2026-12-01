"""
Canonical identity functions (M3).
Generates deterministic IDs for datasets, columns, jobs, and edges.
Uses UUID v5 (namespace-based, deterministic) so the same entity always gets the same ID.
"""
import hashlib
import uuid
from typing import Optional, Tuple

# Namespace UUIDs for different entity types
# Generated once with uuid.uuid4(), then frozen
NAMESPACE_DATASET = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")
NAMESPACE_COLUMN = uuid.UUID("6ba7b811-9dad-11d1-80b4-00c04fd430c9")
NAMESPACE_JOB = uuid.UUID("6ba7b812-9dad-11d1-80b4-00c04fd430ca")
NAMESPACE_EDGE = uuid.UUID("6ba7b813-9dad-11d1-80b4-00c04fd430cb")


# Asset types a catalog row can carry.  Unknown values are upper-cased and
# kept, so a new adapter type is never silently rewritten into a wrong kind.
CANONICAL_ASSET_TYPES = {
    "TABLE": "TABLE",
    "VIEW": "VIEW",
    "MODEL": "MODEL",
    "SOURCE": "SOURCE",
    "DASHBOARD": "DASHBOARD",
    "EXPOSURE": "EXPOSURE",
    "FILE": "FILE",
    "DATASET": "TABLE",
    "SEED": "TABLE",
    "SNAPSHOT": "MODEL",
    "MATERIALIZED_VIEW": "VIEW",
}

# Types that describe the same physical/logical dataset.  A dbt model, its
# materialised table and a SQL file target are one catalog asset, not three;
# dashboards, exposures and files stay distinct from the data they reference.
DATASET_IDENTITY_TYPES = frozenset({"TABLE", "VIEW", "MODEL", "SOURCE"})


def canonical_asset_type(value: str | None) -> str:
    """Normalise an adapter asset type to the stored canonical spelling."""
    raw = str(value or "table").strip().upper().replace(" ", "_").replace("-", "_")
    return CANONICAL_ASSET_TYPES.get(raw, raw or "TABLE")


def asset_identity_kind(value: str | None) -> str:
    """Return the reconciliation group for an asset type.

    ``SOURCE``/``TABLE``/``VIEW``/``MODEL`` all describe one dataset and share
    the ``DATASET`` group.  Anything else is its own kind, so a dashboard named
    after its source table is not merged into that table.
    """
    asset_type = canonical_asset_type(value)
    return "DATASET" if asset_type in DATASET_IDENTITY_TYPES else asset_type


def canonical_import_identity(asset: dict) -> tuple[str, str, str]:
    """Return ``(database_name, schema_name, asset_type)`` for a static import.

    A static upload has no connected database, so the database slot stays empty
    instead of storing the import artifact's name (the old behaviour, which made
    the same table look like a different dataset on every import).  The schema
    comes from the source declaration when it has one (dbt resources carry
    ``metadata.schema``), from the third dbt path segment for ``dbt/...``
    namespaces, and otherwise from the namespace itself (``warehouse.raw``).
    """
    metadata = asset.get("metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    declared_schema = metadata.get("schema")
    schema = declared_schema.strip() if isinstance(declared_schema, str) else ""
    namespace = str(asset.get("namespace") or "").strip()
    if not schema:
        parts = [part for part in namespace.replace("\\", "/").split("/") if part]
        if namespace.lower().startswith("dbt/") and len(parts) >= 3:
            schema = parts[2]
        else:
            # A non-dbt namespace is the schema path already ("warehouse.raw"),
            # so keep it whole.  Qualified names depend on it.
            schema = namespace
    declared_database = metadata.get("database")
    database = declared_database.strip() if isinstance(declared_database, str) else ""
    return (database[:200], schema[:200], canonical_asset_type(asset.get("type") or asset.get("asset_type")))


def normalize_identifier(name: str) -> str:
    """
    Normalize an identifier for canonical ID generation.
    
    Handles:
    - Case differences (convert to lowercase)
    - Quoted identifiers (strip quotes)
    - Whitespace (strip and normalize)
    
    Args:
        name: Raw identifier from source system
    
    Returns:
        Normalized identifier
    
    Examples:
        >>> normalize_identifier('  MyTable  ')
        'mytable'
        >>> normalize_identifier('"Quoted Table"')
        'quoted table'
        >>> normalize_identifier('EMPLOYEES')
        'employees'
    """
    # Strip whitespace
    name = name.strip()
    
    # Remove quotes if present
    if name.startswith('"') and name.endswith('"'):
        name = name[1:-1]
    
    # Convert to lowercase (SQL standard)
    name = name.lower()
    
    return name


def dataset_id(
    source_system: str,
    namespace: str,
    database: str,
    schema: str,
    name: str,
    asset_type: str
) -> uuid.UUID:
    """
    Generate canonical dataset ID from identity tuple.
    
    Same tuple always produces the same UUID (deterministic).
    
    Args:
        source_system: e.g., 'sqlglot', 'dbt', 'openlineage'
        namespace: e.g., 'postgres://localhost:5432'
        database: database name
        schema: schema name
        name: table/view name
        asset_type: 'table', 'view', 'model', etc.
    
    Returns:
        Deterministic UUID v5
    
    Examples:
        >>> id1 = dataset_id('dbt', 'prod', 'analytics', 'public', 'users', 'table')
        >>> id2 = dataset_id('dbt', 'prod', 'analytics', 'public', 'users', 'table')
        >>> id1 == id2
        True
    """
    # Normalize all components
    components = (
        normalize_identifier(source_system),
        normalize_identifier(namespace),
        normalize_identifier(database),
        normalize_identifier(schema),
        normalize_identifier(name),
        normalize_identifier(asset_type),
    )
    
    # Create canonical string
    canonical = "|".join(components)
    
    # Generate UUID v5
    return uuid.uuid5(NAMESPACE_DATASET, canonical)


def column_id(
    dataset_uuid: uuid.UUID,
    column_name: str,
    schema_version: str = "v1"
) -> uuid.UUID:
    """
    Generate canonical column ID.
    
    Args:
        dataset_uuid: UUID of the parent dataset
        column_name: column name
        schema_version: schema version (default: 'v1')
    
    Returns:
        Deterministic UUID v5
    
    Examples:
        >>> ds_id = dataset_id('dbt', 'prod', 'analytics', 'public', 'users', 'table')
        >>> col_id = column_id(ds_id, 'email', 'v1')
        >>> isinstance(col_id, uuid.UUID)
        True
    """
    canonical = f"{dataset_uuid}|{normalize_identifier(column_name)}|{schema_version}"
    return uuid.uuid5(NAMESPACE_COLUMN, canonical)


def job_id(namespace: str, name: str) -> uuid.UUID:
    """
    Generate canonical job ID.
    
    Args:
        namespace: job namespace (e.g., 'airflow_prod')
        name: job name
    
    Returns:
        Deterministic UUID v5
    """
    canonical = f"{normalize_identifier(namespace)}|{normalize_identifier(name)}"
    return uuid.uuid5(NAMESPACE_JOB, canonical)


def edge_id(
    source_uuid: uuid.UUID,
    target_uuid: uuid.UUID,
    granularity: str,
    operator_fingerprint: Optional[str] = None,
    query_fingerprint: Optional[str] = None
) -> uuid.UUID:
    """
    Generate canonical edge ID.
    
    Args:
        source_uuid: source entity UUID (dataset or column)
        target_uuid: target entity UUID (dataset or column)
        granularity: 'DATASET', 'COLUMN', 'TUPLE_CELL'
        operator_fingerprint: optional operator hash
        query_fingerprint: optional query hash
    
    Returns:
        Deterministic UUID v5
    """
    parts = [
        str(source_uuid),
        str(target_uuid),
        normalize_identifier(granularity),
    ]
    
    if operator_fingerprint:
        parts.append(operator_fingerprint)
    if query_fingerprint:
        parts.append(query_fingerprint)
    
    canonical = "|".join(parts)
    return uuid.uuid5(NAMESPACE_EDGE, canonical)


def fingerprint_sql(sql: str, dialect: str = "postgres") -> str:
    """
    Generate a fingerprint for a SQL query.
    
    Uses SHA-256 to create a short, deterministic hash.
    
    Args:
        sql: SQL query string
        dialect: SQL dialect (for future normalization)
    
    Returns:
        16-character hex fingerprint
    
    Examples:
        >>> fp1 = fingerprint_sql("SELECT * FROM users")
        >>> fp2 = fingerprint_sql("SELECT * FROM users")
        >>> fp1 == fp2
        True
        >>> len(fp1)
        16
    """
    # Normalize whitespace
    normalized = " ".join(sql.split())
    
    # Generate SHA-256 hash
    hash_obj = hashlib.sha256(normalized.encode("utf-8"))
    
    # Return first 16 hex characters (64 bits)
    return hash_obj.hexdigest()[:16]


def fingerprint_schema(schema_dict: dict) -> str:
    """
    Generate a fingerprint for a schema definition.
    
    Args:
        schema_dict: Schema as dict (e.g., {"table": {"col1": "int", "col2": "text"}})
    
    Returns:
        16-character hex fingerprint
    
    Examples:
        >>> schema = {"users": {"id": "int", "email": "text"}}
        >>> fp = fingerprint_schema(schema)
        >>> len(fp)
        16
    """
    # Sort keys for deterministic output
    import json
    canonical = json.dumps(schema_dict, sort_keys=True, separators=(",", ":"))
    
    hash_obj = hashlib.sha256(canonical.encode("utf-8"))
    return hash_obj.hexdigest()[:16]


# Validation helpers

def is_valid_uuid(value: str) -> bool:
    """Check if a string is a valid UUID."""
    try:
        uuid.UUID(value)
        return True
    except (ValueError, AttributeError):
        return False


def parse_dataset_components(connection, dataset_id_str: str) -> Optional[Tuple[str, ...]]:
    """Look up the stored identity tuple for a dataset UUID.

    UUID v5 is intentionally not reversible. The supplied connection must be
    a workspace-scoped Kairos connection so RLS limits this lookup to the
    caller's catalog. Returns ``None`` for malformed or invisible IDs.
    """
    try:
        canonical_id = uuid.UUID(str(dataset_id_str))
    except (ValueError, TypeError, AttributeError):
        return None
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT source_system, namespace, database_name, schema_name, name, asset_type
            FROM dataset
            WHERE id = %s
            LIMIT 1
            """,
            (str(canonical_id),),
        )
        row = cursor.fetchone()
    if row is None:
        return None
    fields = (
        "source_system", "namespace", "database_name", "schema_name", "name", "asset_type"
    )
    if hasattr(row, "keys"):
        return tuple(row[field] for field in fields)
    return tuple(row)
