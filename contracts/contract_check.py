import argparse
import json
import os
import re
import subprocess
import sys

from jsonschema.exceptions import SchemaError
from jsonschema.validators import validator_for
from referencing import Registry, Resource

# Foundational files, not real events - excluded from the event_type/filename check.
NON_EVENT_FILES = {"envelope.v1.json", "_template.v1.json"}
IGNORED_DIFF_FILES = {"_template.v1.json"}

# JSON Schema constraints not covered by directional compatibility rules.
# Introducing or modifying any of these (or placing them in newly added schemas)
# triggers a conservative failure unless unchanged from base.
UNSUPPORTED_CONSTRAINING_KEYWORDS = (
    # Numeric
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "multipleOf",
    # String / Content
    "minLength",
    "maxLength",
    "pattern",
    "format",
    "contentEncoding",
    "contentMediaType",
    "contentSchema",
    # Array
    "minItems",
    "maxItems",
    "uniqueItems",
    "minContains",
    "maxContains",
    "additionalItems",
    "unevaluatedItems",
    "contains",
    "prefixItems",
    # Object
    "minProperties",
    "maxProperties",
    "dependencies",
    "dependentSchemas",
    "patternProperties",
    "unevaluatedProperties",
    "propertyNames",
    # Boolean composition / Conditional / Dynamic refs
    "not",
    "oneOf",
    "anyOf",
    "if",
    "then",
    "else",
    "$dynamicRef",
    "$recursiveRef",
    "$vocabulary",
)

# Real convention: "<domain>.<entity>.<action>.v<N>.json" (dots, not underscores).
FILENAME_RE = re.compile(r"^(?P<event_type>.+)\.v(?P<version>\d+)\.json$")


class ContractCheckError(RuntimeError):
    """Raised when Git or environment preconditions fail during contract comparison."""


def _find_const(schema, key):
    """event_type/event_version live either at the top level, or nested inside
    an allOf branch when the schema extends envelope.v1.json via $ref."""
    props = schema.get("properties", {})
    if key in props and "const" in props[key]:
        return props[key]["const"]
    for branch in schema.get("allOf", []):
        value = _find_const(branch, key)
        if value is not None:
            return value
    return None


def _build_registry(schemas_by_name):
    """Build a referencing Registry from a mapping of {filename: parsed_json}."""
    registry = Registry()
    for filename, contents in schemas_by_name.items():
        if not isinstance(contents, dict):
            continue
        resource = Resource.from_contents(contents)
        registry = registry.with_resource(filename, resource)
        if "$id" in contents:
            registry = registry.with_resource(contents["$id"], resource)
    return registry


def _load_json_dir(events_dir):
    """Load valid JSON objects from top-level *.json files in events_dir."""
    schemas = {}
    for filename in sorted(os.listdir(events_dir)):
        if not filename.endswith(".json"):
            continue
        with open(os.path.join(events_dir, filename), encoding="utf-8") as f:
            try:
                schemas[filename] = json.load(f)
            except json.JSONDecodeError:
                continue
    return schemas


def _load_registry(events_dir):
    """So `$ref: envelope.v1.json` resolves locally instead of as a real URL."""
    return _build_registry(_load_json_dir(events_dir))


def _load_example(events_dir, filename):
    """Real examples live in events/examples/, under either naming convention
    actually used in this repo: same filename as the schema, or
    '<name-without-.json>.example.json'."""
    examples_dir = os.path.join(events_dir, "examples")

    same_name = os.path.join(examples_dir, filename)
    if os.path.exists(same_name):
        with open(same_name, encoding="utf-8") as f:
            return [json.load(f)]

    dotted_name = os.path.join(
        examples_dir, filename[: -len(".json")] + ".example.json"
    )
    if os.path.exists(dotted_name):
        with open(dotted_name, encoding="utf-8") as f:
            return [json.load(f)]

    return []


def check_contracts(target_dir):
    events_dir = os.path.join(target_dir, "events")
    if not os.path.exists(events_dir):
        print(f"Error: Directory {events_dir} not found.")
        sys.exit(1)

    has_errors = False
    registry = _load_registry(events_dir)

    for filename in os.listdir(events_dir):
        if not filename.endswith(".json"):
            continue

        filepath = os.path.join(events_dir, filename)
        with open(filepath, encoding="utf-8") as f:
            try:
                contract = json.load(f)
            except json.JSONDecodeError as e:
                print(f"[{filename}] JSON Parse Error: {e!s}")
                has_errors = True
                continue

        # 1. Validate the schema itself, using the validator the schema's own
        # $schema asks for (several real schemas declare draft 2020-12, not draft-07).
        ValidatorClass = validator_for(contract)
        try:
            ValidatorClass.check_schema(contract)
        except SchemaError as e:
            print(
                f"[{filename}] Invalid Schema Error at path {list(e.path)}: {e.message}"
            )
            has_errors = True
            continue

        if filename in NON_EVENT_FILES:
            continue

        # 2. Check file name matches event_type and version.
        event_type = _find_const(contract, "event_type")
        event_version = _find_const(contract, "event_version")

        match = FILENAME_RE.match(filename)
        filename_version = match.group("version") if match else None

        if event_type is None:
            print(
                f"[{filename}] Naming Error: no const 'event_type' found to check filename against."
            )
            has_errors = True
        elif match is None or match.group("event_type") != event_type:
            expected_filename = (
                f"{event_type}.v{event_version or filename_version or '<N>'}.json"
            )
            print(
                f"[{filename}] Naming Error: File name does not match event_type '{event_type}'. "
                f"Expected '{expected_filename}'."
            )
            has_errors = True
        elif event_version is not None and str(event_version) != filename_version:
            print(
                f"[{filename}] Naming Error: File name version 'v{filename_version}' does not match "
                f"schema event_version '{event_version}'."
            )
            has_errors = True

        # 3. Validate the real example(s) against this schema + envelope.
        examples = _load_example(events_dir, filename)
        if not examples:
            print(
                f"[{filename}] Warning: No example found in events/examples/ to validate."
            )

        validator = ValidatorClass(contract, registry=registry)
        for i, example in enumerate(examples):
            errors = sorted(
                validator.iter_errors(example), key=lambda e: [str(p) for p in e.path]
            )
            for error in errors:
                field_path = (
                    "->".join(str(p) for p in error.path) if error.path else "root"
                )
                print(
                    f"[{filename}] Example {i} Validation Error on field '{field_path}': {error.message}"
                )
                has_errors = True

    return has_errors


def _run_git(cwd, args):
    """Run a read-only git command and return stdout, raising ContractCheckError on failure."""
    try:
        proc = subprocess.run(
            ["git", "-C", cwd, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
    except OSError as exc:
        raise ContractCheckError(f"Failed to invoke git: {exc}") from exc

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise ContractCheckError(f"Git command `git {' '.join(args)}` failed: {detail}")
    return proc.stdout


def _resolve_git_context(target_dir, ref):
    """Resolve the repository root, relative events path, and verified commit SHA."""
    if not ref or not ref.strip():
        raise ContractCheckError("--against requires a non-empty Git reference.")

    events_abs = os.path.abspath(os.path.join(target_dir, "events"))
    if not os.path.exists(events_abs):
        raise ContractCheckError(f"Directory {events_abs} not found.")

    repo_root = _run_git(events_abs, ["rev-parse", "--show-toplevel"]).strip()
    repo_root_abs = os.path.abspath(repo_root)

    try:
        common = os.path.commonpath([repo_root_abs, events_abs])
    except ValueError as exc:
        raise ContractCheckError(
            f"Events directory {events_abs} is outside Git repository {repo_root_abs}."
        ) from exc

    if common != repo_root_abs:
        raise ContractCheckError(
            f"Events directory {events_abs} is outside Git repository {repo_root_abs}."
        )

    rel_events = os.path.relpath(events_abs, repo_root_abs).replace(os.sep, "/")
    if rel_events == ".":
        rel_events = ""

    clean_ref = ref.strip()
    try:
        commit = _run_git(
            repo_root_abs,
            ["rev-parse", "--verify", "--end-of-options", f"{clean_ref}^{{commit}}"],
        ).strip()
    except ContractCheckError as exc:
        raise ContractCheckError(
            f"Unable to resolve Git reference '{clean_ref}': {exc}"
        ) from exc

    return repo_root_abs, rel_events, commit


def _load_git_json_tree(repo_root, commit, rel_dir):
    """Read top-level *.json objects from `rel_dir` at `commit` without changing branches."""
    prefix = f"{rel_dir}/" if rel_dir else ""
    ls_target = prefix if prefix else "."
    raw_list = _run_git(repo_root, ["ls-tree", "--name-only", commit, ls_target])

    items = {}
    for entry in raw_list.splitlines():
        entry = entry.strip()
        if not entry or not entry.endswith(".json"):
            continue
        if prefix and not entry.startswith(prefix):
            continue
        rel_name = entry[len(prefix) :] if prefix else entry
        if "/" in rel_name:
            continue

        raw_content = _run_git(repo_root, ["show", f"{commit}:{entry}"])
        try:
            items[rel_name] = json.loads(raw_content)
        except json.JSONDecodeError as exc:
            raise ContractCheckError(
                f"Base contract '{entry}' at {commit[:12]} is not valid JSON: {exc}"
            ) from exc
    return items


def _load_base_examples(base_examples_map, filename):
    """Return matching example payloads from base Git examples map."""
    if filename in base_examples_map:
        return [base_examples_map[filename]]
    dotted = filename[: -len(".json")] + ".example.json"
    if dotted in base_examples_map:
        return [base_examples_map[dotted]]
    return []


def _normalize_types(type_val):
    if isinstance(type_val, str):
        return {type_val}
    if isinstance(type_val, list):
        return set(type_val)
    return None


def _missing_accepted_types(base_types, curr_types):
    """Return previously accepted JSON Schema types no longer accepted by curr_types."""
    if curr_types is None:
        return set()
    if base_types is None:
        return {"<any>"}

    missing = set()
    for t in base_types:
        if t in curr_types:
            continue
        if t == "integer" and "number" in curr_types:
            # In JSON Schema, 'number' accepts all 'integer' values.
            continue
        missing.add(t)
    return missing


def _verify_all_refs_resolve(node, root_schema, registry, *, filename, side):
    """Ensure every JSON Schema $ref anywhere in the schema resolves cleanly."""
    if not isinstance(node, dict):
        return

    ref_target = node.get("$ref")
    if isinstance(ref_target, str):
        try:
            resolver = registry.resolver_with_root(Resource.from_contents(root_schema))
            resolver.lookup(ref_target)
        except Exception as exc:
            raise ContractCheckError(
                f"[{filename}] Unable to resolve {side} $ref '{ref_target}': {exc}"
            ) from exc

    for key in (
        "properties",
        "$defs",
        "definitions",
        "patternProperties",
        "dependentSchemas",
    ):
        sub = node.get(key)
        if isinstance(sub, dict):
            for child in sub.values():
                _verify_all_refs_resolve(
                    child, root_schema, registry, filename=filename, side=side
                )

    for key in ("allOf", "oneOf", "anyOf", "prefixItems"):
        sub_list = node.get(key)
        if isinstance(sub_list, list):
            for child in sub_list:
                _verify_all_refs_resolve(
                    child, root_schema, registry, filename=filename, side=side
                )

    for key in (
        "items",
        "additionalProperties",
        "not",
        "if",
        "then",
        "else",
        "contains",
        "propertyNames",
        "unevaluatedProperties",
    ):
        child = node.get(key)
        if isinstance(child, dict):
            _verify_all_refs_resolve(
                child, root_schema, registry, filename=filename, side=side
            )


def _intersect_types(types_a, types_b):
    """Return intersection of two JSON Schema type sets and a conflict flag."""
    if types_a is None:
        return types_b, False
    if types_b is None:
        return types_a, False

    result = set()
    for t in types_a:
        if t in types_b or (t == "integer" and "number" in types_b):
            result.add(t)
    for t in types_b:
        if t == "integer" and "number" in types_a:
            result.add(t)

    return result, len(result) == 0


def _merge_property_schema(existing, incoming):
    """Combine property constraints via allOf rather than overwriting."""
    if existing == incoming:
        return existing
    return {"allOf": [existing, incoming]}


def _merge_effective_layer(
    acc,
    acc_props,
    acc_required,
    acc_dep_req,
    unsupported,
    conflicts,
    src_dict,
    src_props,
    src_required,
    src_dep_req,
    src_unsupported,
    src_conflicts,
):
    """Intersect constraints from a resolved schema layer ($ref, allOf branch, or self)."""
    conflicts.extend(src_conflicts)
    for kw, items in src_unsupported.items():
        unsupported.setdefault(kw, []).extend(items)

    if "type" in src_dict:
        src_types = _normalize_types(src_dict["type"])
        if "type" not in acc:
            acc["type"] = sorted(src_types) if src_types is not None else None
        else:
            acc_types = _normalize_types(acc["type"])
            inter, conflicted = _intersect_types(acc_types, src_types)
            if conflicted:
                conflicts.append(
                    f"conflicting 'type' constraints across allOf/$ref "
                    f"({sorted(acc_types) if acc_types is not None else 'any'} vs "
                    f"{sorted(src_types) if src_types is not None else 'any'})"
                )
            acc["type"] = sorted(inter)

    if "const" in src_dict:
        if "const" in acc and acc["const"] != src_dict["const"]:
            conflicts.append(
                f"conflicting 'const' constraints across allOf/$ref "
                f"({acc['const']!r} vs {src_dict['const']!r})"
            )
        else:
            acc["const"] = src_dict["const"]

    if "enum" in src_dict:
        src_enum = list(src_dict["enum"])
        if "enum" in acc:
            inter_enum = [v for v in acc["enum"] if v in src_enum]
            if not inter_enum:
                conflicts.append(
                    f"conflicting 'enum' constraints across allOf/$ref "
                    f"({acc['enum']!r} vs {src_enum!r})"
                )
            acc["enum"] = inter_enum
        else:
            acc["enum"] = src_enum

    if "additionalProperties" in src_dict:
        ap_val = src_dict["additionalProperties"]
        if isinstance(ap_val, bool):
            # False from any branch strictly forbids additional properties.
            acc["additionalProperties"] = not (
                acc.get("additionalProperties") is False or ap_val is False
            )
        else:
            unsupported.setdefault("additionalProperties", []).append(ap_val)

    for prop_name, prop_schema in src_props.items():
        if prop_name not in acc_props:
            acc_props[prop_name] = prop_schema
        else:
            acc_props[prop_name] = _merge_property_schema(
                acc_props[prop_name], prop_schema
            )

    acc_required.update(src_required)

    for trig, deps in src_dep_req.items():
        acc_dep_req[trig] = sorted(set(acc_dep_req.get(trig, [])) | set(deps))

    if "items" in src_dict:
        items_val = src_dict["items"]
        if isinstance(items_val, dict):
            if "items" not in acc:
                acc["items"] = items_val
            elif isinstance(acc["items"], dict):
                acc["items"] = _merge_property_schema(acc["items"], items_val)
        else:
            unsupported.setdefault("items", []).append(items_val)


def _resolve_effective_node(
    node, root_schema, registry, _ancestor_refs=None, *, filename=None, side="schema"
):
    """Merge local $ref and allOf branches using JSON Schema intersection semantics.

    Returns (merged_dict, used_ref_bool, unsupported_constructs_dict, conflicts_list).
    Raises ContractCheckError on direct self-referential $ref cycles or unresolvable $refs.
    """
    if not isinstance(node, dict):
        return {}, False, {}, []

    ancestor_refs = set() if _ancestor_refs is None else set(_ancestor_refs)
    merged = {}
    merged_props = {}
    merged_required = set()
    merged_dep_req = {}
    used_ref = False
    unsupported = {}
    conflicts = []

    ref_target = node.get("$ref")
    if isinstance(ref_target, str):
        label = f"[{filename}] " if filename else ""
        if ref_target in ancestor_refs:
            raise ContractCheckError(
                f"{label}Cyclic {side} $ref '{ref_target}' detected during compatibility comparison."
            )
        used_ref = True
        try:
            resolver = registry.resolver_with_root(Resource.from_contents(root_schema))
            resolved_contents = resolver.lookup(ref_target).contents
        except Exception as exc:
            raise ContractCheckError(
                f"{label}Unable to resolve {side} $ref '{ref_target}' during compatibility comparison: {exc}"
            ) from exc

        res_dict, _, res_unsup, res_conflicts = _resolve_effective_node(
            resolved_contents,
            root_schema,
            registry,
            ancestor_refs | {ref_target},
            filename=filename,
            side=side,
        )
        _merge_effective_layer(
            merged,
            merged_props,
            merged_required,
            merged_dep_req,
            unsupported,
            conflicts,
            res_dict,
            res_dict.get("properties", {}),
            res_dict.get("required", []),
            res_dict.get("dependentRequired", {}),
            res_unsup,
            res_conflicts,
        )

    for branch in node.get("allOf", []):
        b_dict, b_ref, b_unsup, b_conflicts = _resolve_effective_node(
            branch,
            root_schema,
            registry,
            ancestor_refs,
            filename=filename,
            side=side,
        )
        used_ref = used_ref or b_ref
        _merge_effective_layer(
            merged,
            merged_props,
            merged_required,
            merged_dep_req,
            unsupported,
            conflicts,
            b_dict,
            b_dict.get("properties", {}),
            b_dict.get("required", []),
            b_dict.get("dependentRequired", {}),
            b_unsup,
            b_conflicts,
        )

    own_scalar = {}
    own_unsup = {}
    for k, v in node.items():
        if k in UNSUPPORTED_CONSTRAINING_KEYWORDS:
            own_unsup.setdefault(k, []).append(v)
        elif k not in (
            "$ref",
            "allOf",
            "properties",
            "required",
            "dependentRequired",
        ):
            own_scalar[k] = v

    _merge_effective_layer(
        merged,
        merged_props,
        merged_required,
        merged_dep_req,
        unsupported,
        conflicts,
        own_scalar,
        node.get("properties", {}),
        node.get("required", []),
        node.get("dependentRequired", {}),
        own_unsup,
        [],
    )

    if "const" in merged and "enum" in merged and merged["const"] not in merged["enum"]:
        conflicts.append(
            f"conflicting 'const' and 'enum' constraints ({merged['const']!r} not in {merged['enum']!r})"
        )

    for kw, vals in unsupported.items():
        if len(vals) > 1 and any(v != vals[0] for v in vals[1:]):
            conflicts.append(
                f"conflicting '{kw}' constraints across allOf/$ref branches ({vals!r})"
            )

    if merged_props:
        merged["properties"] = merged_props
    if merged_required:
        merged["required"] = sorted(merged_required)
    if merged_dep_req:
        merged["dependentRequired"] = merged_dep_req
    return merged, used_ref, unsupported, conflicts


def _inspect_added_node(
    filename,
    path,
    curr_node,
    curr_root,
    curr_registry,
    breaking_messages,
    visited_refs=None,
):
    """Recursively validate newly added properties/items for unsupported constraints and conflicts."""
    if isinstance(curr_node, bool):
        if curr_node is False:
            breaking_messages.append(
                f"[{filename}] Unsupported Schema Construct in added schema at '{path}': "
                "boolean schema 'false' cannot be verified automatically."
            )
        return

    curr_eff, curr_used_ref, curr_unsupported, curr_conflicts = _resolve_effective_node(
        curr_node, curr_root, curr_registry, filename=filename, side="current"
    )

    if visited_refs is None:
        visited_refs = set()
    if curr_used_ref:
        sig = json.dumps(
            {
                "eff": curr_eff,
                "unsupported": curr_unsupported,
                "conflicts": curr_conflicts,
            },
            sort_keys=True,
        )
        if sig in visited_refs:
            return
        visited_refs = visited_refs | {sig}

    for conflict in curr_conflicts:
        breaking_messages.append(
            f"[{filename}] Conflicting Schema Constraints in added schema at '{path}': {conflict}."
        )

    for kw in sorted(curr_unsupported):
        breaking_messages.append(
            f"[{filename}] Unsupported Schema Construct in added schema at '{path}': "
            f"'{kw}' ({curr_unsupported[kw]!r}) cannot be verified automatically."
        )

    for prop_name, prop_schema in sorted(curr_eff.get("properties", {}).items()):
        _inspect_added_node(
            filename,
            f"{path}.{prop_name}",
            prop_schema,
            curr_root,
            curr_registry,
            breaking_messages,
            visited_refs,
        )

    if isinstance(curr_eff.get("items"), (dict, bool)):
        _inspect_added_node(
            filename,
            f"{path}[]",
            curr_eff["items"],
            curr_root,
            curr_registry,
            breaking_messages,
            visited_refs,
        )


def _compare_schema_nodes(
    filename,
    path,
    base_node,
    curr_node,
    base_root,
    curr_root,
    base_registry,
    curr_registry,
    breaking_messages,
    visited_ref_pairs=None,
):
    """Compare effective schema nodes across the supported compatibility rule subset:
    - Removing existing fields is breaking.
    - Narrowing/removing accepted data types is breaking; widening is allowed.
    - Changing const, introducing a new enum restriction, or removing enum values is breaking.
    - Adding new required fields (or constraining existing fields via dependentRequired) is breaking.
    - Tightening additionalProperties to false is breaking.
    - Conflicting allOf branches or introduced/modified unsupported constraints fail explicitly.
    - Newly added properties/nested schemas are recursively checked for unsupported constraints and conflicts.
    """
    base_eff, base_used_ref, base_unsupported, _base_conflicts = (
        _resolve_effective_node(
            base_node, base_root, base_registry, filename=filename, side="base"
        )
    )
    curr_eff, curr_used_ref, curr_unsupported, curr_conflicts = _resolve_effective_node(
        curr_node, curr_root, curr_registry, filename=filename, side="current"
    )

    if visited_ref_pairs is None:
        visited_ref_pairs = set()

    if base_used_ref or curr_used_ref:
        pair_key = (
            json.dumps(
                {"eff": base_eff, "unsupported": base_unsupported}, sort_keys=True
            ),
            json.dumps(
                {
                    "eff": curr_eff,
                    "unsupported": curr_unsupported,
                    "conflicts": curr_conflicts,
                },
                sort_keys=True,
            ),
        )
        if pair_key in visited_ref_pairs:
            return
        visited_ref_pairs = visited_ref_pairs | {pair_key}

    for conflict in curr_conflicts:
        breaking_messages.append(
            f"[{filename}] Conflicting Schema Constraints at '{path}': {conflict}."
        )

    for kw in sorted(curr_unsupported):
        if base_unsupported.get(kw) != curr_unsupported.get(kw):
            breaking_messages.append(
                f"[{filename}] Unsupported Schema Construct at '{path}': '{kw}' was "
                f"introduced or modified (base={base_unsupported.get(kw)!r}, "
                f"current={curr_unsupported.get(kw)!r}); automatic backward-compatibility "
                "analysis cannot verify this change."
            )

    base_types = _normalize_types(base_eff.get("type"))
    curr_types = _normalize_types(curr_eff.get("type"))
    missing_types = _missing_accepted_types(base_types, curr_types)
    if missing_types:
        breaking_messages.append(
            f"[{filename}] Breaking Change at '{path}': narrowed data type "
            f"(removed accepted type(s) {sorted(missing_types)}; "
            f"base={sorted(base_types) if base_types is not None else 'any'}, "
            f"current={sorted(curr_types) if curr_types is not None else 'any'})."
        )

    if "const" in base_eff and (
        "const" not in curr_eff or curr_eff["const"] != base_eff["const"]
    ):
        breaking_messages.append(
            f"[{filename}] Breaking Change at '{path}': const changed from "
            f"{base_eff['const']!r} to {curr_eff.get('const')!r}."
        )

    if "enum" in curr_eff:
        if "enum" not in base_eff:
            breaking_messages.append(
                f"[{filename}] Breaking Change at '{path}': introduced enum restriction "
                f"{curr_eff['enum']}."
            )
        else:
            missing_enum = [v for v in base_eff["enum"] if v not in curr_eff["enum"]]
            if missing_enum:
                breaking_messages.append(
                    f"[{filename}] Breaking Change at '{path}': removed allowed enum value(s) "
                    f"{missing_enum}."
                )

    if (
        base_eff.get("additionalProperties", True) is not False
        and curr_eff.get("additionalProperties") is False
    ):
        breaking_messages.append(
            f"[{filename}] Breaking Change at '{path}': additionalProperties changed to false."
        )

    base_req = set(base_eff.get("required", []))
    curr_req = set(curr_eff.get("required", []))
    added_req = sorted(curr_req - base_req)
    if added_req:
        breaking_messages.append(
            f"[{filename}] Breaking Change at '{path}': added required field(s) {added_req}."
        )

    base_props = base_eff.get("properties", {})
    curr_props = curr_eff.get("properties", {})

    base_dep_req = base_eff.get("dependentRequired", {})
    curr_dep_req = curr_eff.get("dependentRequired", {})
    if base_dep_req != curr_dep_req:
        for trigger_field, deps in curr_dep_req.items():
            if base_dep_req.get(trigger_field) == deps:
                continue
            if trigger_field in base_props or any(d in base_props for d in deps):
                breaking_messages.append(
                    f"[{filename}] Breaking Change at '{path}': modified dependentRequired "
                    f"constraint involving existing field(s) ('{trigger_field}' -> {deps})."
                )

    for prop in sorted(base_props):
        prop_path = prop if path == "root" else f"{path}.{prop}"
        if prop not in curr_props:
            breaking_messages.append(
                f"[{filename}] Breaking Change at '{path}': removed field '{prop}'."
            )
            continue
        _compare_schema_nodes(
            filename,
            prop_path,
            base_props[prop],
            curr_props[prop],
            base_root,
            curr_root,
            base_registry,
            curr_registry,
            breaking_messages,
            visited_ref_pairs,
        )

    for prop in sorted(curr_props):
        if prop not in base_props:
            prop_path = prop if path == "root" else f"{path}.{prop}"
            _inspect_added_node(
                filename,
                prop_path,
                curr_props[prop],
                curr_root,
                curr_registry,
                breaking_messages,
            )

    if isinstance(base_eff.get("items"), dict) and isinstance(
        curr_eff.get("items"), dict
    ):
        _compare_schema_nodes(
            filename,
            f"{path}[]",
            base_eff["items"],
            curr_eff["items"],
            base_root,
            curr_root,
            base_registry,
            curr_registry,
            breaking_messages,
            visited_ref_pairs,
        )
    elif "items" not in base_eff and isinstance(curr_eff.get("items"), dict):
        _inspect_added_node(
            filename,
            f"{path}[]",
            curr_eff["items"],
            curr_root,
            curr_registry,
            breaking_messages,
        )


def check_breaking_changes(target_dir, against_ref):
    """Compare current contract schemas in target_dir/events against Git ref."""
    repo_root, rel_events, commit = _resolve_git_context(target_dir, against_ref)
    events_dir = os.path.join(target_dir, "events")

    base_schemas = _load_git_json_tree(repo_root, commit, rel_events)
    examples_rel = f"{rel_events}/examples" if rel_events else "examples"
    base_examples_map = _load_git_json_tree(repo_root, commit, examples_rel)
    curr_schemas = _load_json_dir(events_dir)

    base_registry = _build_registry(base_schemas)
    curr_registry = _build_registry(curr_schemas)

    breaking_messages = []

    for filename in sorted(base_schemas):
        if filename in IGNORED_DIFF_FILES:
            continue

        if filename not in curr_schemas:
            breaking_messages.append(
                f"[{filename}] Breaking Change: contract file removed relative to "
                f"'{against_ref}' ({commit[:12]})."
            )
            continue

        base_schema = base_schemas[filename]
        curr_schema = curr_schemas[filename]

        _verify_all_refs_resolve(
            base_schema, base_schema, base_registry, filename=filename, side="base"
        )
        _verify_all_refs_resolve(
            curr_schema, curr_schema, curr_registry, filename=filename, side="current"
        )

        _compare_schema_nodes(
            filename,
            "root",
            base_schema,
            curr_schema,
            base_schema,
            curr_schema,
            base_registry,
            curr_registry,
            breaking_messages,
        )

        # Always re-validate base examples against the full current schema + registry
        # so breaking edits in shared schemas (e.g. envelope.v1.json) are caught even
        # when the individual event schema file itself did not change.
        if filename not in NON_EVENT_FILES:
            ValidatorClass = validator_for(curr_schema)
            validator = ValidatorClass(curr_schema, registry=curr_registry)
            for i, base_example in enumerate(
                _load_base_examples(base_examples_map, filename)
            ):
                errors = sorted(
                    validator.iter_errors(base_example),
                    key=lambda e: [str(p) for p in e.path],
                )
                for error in errors:
                    field_path = (
                        "->".join(str(p) for p in error.path) if error.path else "root"
                    )
                    breaking_messages.append(
                        f"[{filename}] Breaking Change: base example {i} from '{against_ref}' "
                        f"fails current schema on '{field_path}': {error.message}"
                    )

    for msg in breaking_messages:
        print(msg)

    return bool(breaking_messages)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Validate event contracts.")
    parser.add_argument("directory", help="Base contracts directory (e.g., contracts/)")
    parser.add_argument(
        "--against",
        metavar="REF",
        default=None,
        help="Optional Git reference to compare current contracts against for breaking changes.",
    )
    args = parser.parse_args()

    errors_found = check_contracts(args.directory)
    breaking_found = False
    if args.against is not None:
        try:
            breaking_found = check_breaking_changes(args.directory, args.against)
        except ContractCheckError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)

    sys.exit(1 if (errors_found or breaking_found) else 0)
