# Runs with `terraform test`: a mocked Google provider, so nothing is created and no account is needed.
mock_provider "google" {}

variables {
  project        = "test-project"
  source_archive = "tests/fixtures/robin.tar.gz"
}

run "nothing_is_reachable_from_the_internet" {
  command = plan

  assert {
    condition     = google_compute_firewall.iap_ssh.source_ranges == toset(["35.235.240.0/20"])
    error_message = "Only Google's IAP range may connect."
  }
  assert {
    condition     = length(google_compute_firewall.iap_ssh.allow) == 1 && one(google_compute_firewall.iap_ssh.allow).ports == tolist(["22"])
    error_message = "Only SSH (for the IAP tunnel) is open; the UI is reached through the tunnel."
  }
  assert {
    condition     = length(google_compute_instance.vm.network_interface[0].access_config) == 0
    error_message = "The VM has no external IP."
  }
  assert {
    condition     = google_storage_bucket.src.public_access_prevention == "enforced"
    error_message = "The code bucket is never public."
  }
}

run "the_vm_gets_only_the_roles_it_uses" {
  command = plan

  assert {
    condition     = toset([for m in google_project_iam_member.vm : m.role]) == toset(["roles/aiplatform.user", "roles/logging.logWriter"])
    error_message = "The VM's service account has only model access and logging at project level."
  }
  assert {
    condition     = length(google_secret_manager_secret_iam_member.gemini_key) == 0
    error_message = "No secret access without a key secret."
  }
}

run "a_gemini_key_comes_from_secret_manager_never_terraform" {
  command = plan

  variables {
    model_provider        = "gemini-api"
    gemini_api_key_secret = "robin-gemini-key"
  }

  assert {
    condition     = google_secret_manager_secret_iam_member.gemini_key[0].secret_id == "robin-gemini-key"
    error_message = "The VM may read the key's secret."
  }
  assert {
    condition     = strcontains(google_compute_instance.vm.metadata_startup_script, "gcloud secrets versions access latest --secret='robin-gemini-key'")
    error_message = "The VM reads the key from Secret Manager at boot."
  }
  assert {
    condition     = strcontains(google_compute_instance.vm.metadata_startup_script, "\\1 gemini-api")
    error_message = "The VM's settings switch to the Gemini API."
  }
}

run "the_model_provider_is_checked" {
  command = plan

  variables {
    model_provider = "openai"
  }
  expect_failures = [var.model_provider]
}

run "people_get_only_tunnel_and_login_access" {
  command = plan

  variables {
    ssh_members = ["user:someone@example.com"]
  }

  assert {
    condition     = toset([for m in google_project_iam_member.ssh : m.role]) == toset(["roles/iap.tunnelResourceAccessor", "roles/compute.osAdminLogin"])
    error_message = "People get the IAP tunnel and OS Login, nothing broader."
  }
}
