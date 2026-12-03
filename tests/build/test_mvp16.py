"""Compatibility entry point; default pytest collects tests/test_release_stabilization.py."""
from tests.test_release_stabilization import (
    test_all_acceptance_scripts_bash_syntax_and_guarded_arrays,
    test_guarded_empty_and_nonempty_arrays_preserve_arguments,
    test_release_smoke_reports_required_and_optional_imports,
    test_release_smoke_missing_core_import_fails,
)
