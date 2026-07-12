from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_desktop_runtime
import test_installer_contract


TESTS = (
    test_desktop_runtime.test_non_frozen_resource_root,
    test_desktop_runtime.test_frozen_resource_root,
    test_desktop_runtime.test_user_data_and_migration_never_overwrite,
    test_desktop_runtime.test_dpapi_roundtrip_and_cookie_store_has_no_plain_cookie,
    test_desktop_runtime.test_sensitive_redaction,
    test_desktop_runtime.test_desktop_write_api_rejects_missing_token,
    test_installer_contract.test_required_desktop_files_exist,
    test_installer_contract.test_pyinstaller_contract,
    test_installer_contract.test_msi_contract,
    test_installer_contract.test_security_and_release_gates,
    test_installer_contract.test_github_artifact_signing_contract,
    test_installer_contract.test_desktop_prompts_have_no_mojibake_markers,
    test_installer_contract.test_windows_abi_uses_native_bool_and_handle_types,
    test_installer_contract.test_wix_generator_handles_deep_webview_tree,
)


def main() -> int:
    for test in TESTS:
        test()
        print(f"PASS {test.__name__}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
