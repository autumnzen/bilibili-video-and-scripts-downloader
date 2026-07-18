from __future__ import annotations

import test_app_smoke


def main() -> int:
    tests = [
        test_app_smoke.test_web_state_parser_and_image_urls_are_resilient,
        test_app_smoke.test_ugc_metadata_falls_back_to_web_state_when_api_is_rejected,
        test_app_smoke.test_pgc_metadata_falls_back_to_web_state_when_api_is_rejected,
        test_app_smoke.test_output_directory_requires_explicit_creation_and_rejects_file_paths,
        test_app_smoke.test_task_submission_rejects_unconfirmed_missing_output_directory,
        test_app_smoke.test_password_login_never_succeeds_with_plain_password,
        test_app_smoke.test_invalid_manual_cookie_does_not_overwrite_saved_login,
        test_app_smoke.test_bilibili_get_text_uses_urlopen_without_cookie_jar,
        test_app_smoke.test_bilibili_get_text_retries_transient_url_error,
        test_app_smoke.test_nav_minus_101_means_reachable_but_logged_out,
        test_app_smoke.test_qr_preflight_accepts_minus_101_and_generates_official_qr,
        test_app_smoke.test_qr_success_code_zero_is_not_treated_as_failure,
        test_app_smoke.test_cookie_store_reuses_qr_network_for_validation,
        test_app_smoke.test_cookie_validation_falls_back_from_stale_proxy_to_direct,
        test_app_smoke.test_cookie_storage_checkpoint_does_not_repeat_network_error,
        test_app_smoke.test_saved_login_route_is_passed_to_ytdlp,
        test_app_smoke.test_qr_cookie_without_valid_nav_is_not_reported_as_logged_in,
        test_app_smoke.test_qr_session_keeps_the_selected_proxy_route,
        test_app_smoke.test_qr_start_requires_both_login_hosts_to_be_reachable,
        test_app_smoke.test_browser_cookie_filter_keeps_only_bilibili,
        test_app_smoke.test_ytdlp_transcript_generation,
        test_app_smoke.test_ytdlp_is_bundled_and_verified,
        test_app_smoke.test_range_downloader_writes_expected_file,
        test_app_smoke.test_range_downloader_isolates_equal_sized_streams_by_state_file,
        test_app_smoke.test_range_downloader_does_not_trust_legacy_shared_chunk_state,
        test_app_smoke.test_result_actions_only_open_registered_task_outputs,
        test_app_smoke.test_http_open_task_endpoint_uses_whitelisted_path,
        test_app_smoke.test_bilibili_api_download_fallback_writes_media,
        test_app_smoke.test_bilibili_api_parses_pgc_episode_metadata,
        test_app_smoke.test_bilibili_api_download_fallback_uses_pgc_playurl_for_episode,
        test_app_smoke.test_server_parse_pgc_skips_ytdlp_bangumi_412,
        test_app_smoke.test_download_task_uses_native_range_without_ytdlp_probe_or_download,
        test_app_smoke.test_frontend_progress_summary_uses_a_full_width_stage_and_two_secondary_cells,
        test_app_smoke.test_pgc_playurl_quality_falls_back_to_available_stream,
        test_app_smoke.test_pgc_playurl_normalizes_nested_video_info_and_preserves_auth_flags,
        test_app_smoke.test_pgc_preview_falls_back_to_x_player_playurl_when_available,
        test_app_smoke.test_pgc_preview_tries_web_v2_playurl_before_permission_error,
        test_app_smoke.test_pgc_preview_stream_is_not_reported_as_full_downloadable,
        test_app_smoke.test_ffmpeg_detection_shape,
        test_app_smoke.test_ffmpeg_merges_separate_video_and_audio_streams,
        test_app_smoke.test_server_imports,
        test_app_smoke.test_http_shell_serves_index_and_app_api,
        test_app_smoke.test_frontend_workbench_layout_and_controls_are_wired,
        test_app_smoke.test_server_uses_exclusive_listener,
    ]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
