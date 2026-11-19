# Robin (bta) on one VM: a single process with SQLite and Chromium, as the build instructions require.
# Nothing is reachable from the internet. People reach the UI through an IAP SSH tunnel (README).

locals {
  apis = ["compute.googleapis.com", "iap.googleapis.com", "aiplatform.googleapis.com",
  "secretmanager.googleapis.com", "storage.googleapis.com"]
  iap_range = "35.235.240.0/20" # Google's IAP TCP forwarding range
  sa_roles  = ["roles/aiplatform.user", "roles/logging.logWriter"]
}

resource "google_project_service" "apis" {
  for_each           = toset(local.apis)
  service            = each.value
  disable_on_destroy = false # other things in the project may use them
}

# Network: its own VPC so teardown leaves the project as it was.
resource "google_compute_network" "vpc" {
  name                    = "${var.name}-vpc"
  auto_create_subnetworks = false
  depends_on              = [google_project_service.apis]
}

resource "google_compute_subnetwork" "subnet" {
  name                     = "${var.name}-subnet"
  network                  = google_compute_network.vpc.id
  region                   = var.region
  ip_cidr_range            = "10.20.0.0/24"
  private_ip_google_access = true
}

resource "google_compute_firewall" "iap_ssh" {
  name          = "${var.name}-iap-ssh"
  network       = google_compute_network.vpc.id
  direction     = "INGRESS"
  source_ranges = [local.iap_range]
  target_tags   = [var.name]
  allow {
    protocol = "tcp"
    ports    = ["22"]
  }
}

# No external IP: outbound (sites, models, packages) goes through Cloud NAT.
resource "google_compute_router" "router" {
  name    = "${var.name}-router"
  network = google_compute_network.vpc.id
  region  = var.region
}

resource "google_compute_router_nat" "nat" {
  name                               = "${var.name}-nat"
  router                             = google_compute_router.router.name
  region                             = var.region
  nat_ip_allocate_option             = "AUTO_ONLY"
  source_subnetwork_ip_ranges_to_nat = "ALL_SUBNETWORKS_ALL_IP_RANGES"
}

# Identity: the VM's own service account, with only what it uses.
resource "google_service_account" "vm" {
  account_id   = "${var.name}-vm"
  display_name = "Robin agent VM"
  depends_on   = [google_project_service.apis]
}

resource "google_project_iam_member" "vm" {
  for_each = toset(local.sa_roles)
  project  = var.project
  role     = each.value
  member   = "serviceAccount:${google_service_account.vm.email}"
}

resource "google_secret_manager_secret_iam_member" "gemini_key" {
  count     = var.gemini_api_key_secret == "" ? 0 : 1
  secret_id = var.gemini_api_key_secret
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.vm.email}"
}

# People who may reach the VM: the IAP tunnel, OS Login with sudo, and acting as the VM's service account.
resource "google_project_iam_member" "ssh" {
  for_each = { for pair in setproduct(var.ssh_members, ["roles/iap.tunnelResourceAccessor", "roles/compute.osAdminLogin"]) : "${pair[0]} ${pair[1]}" => pair }
  project  = var.project
  role     = each.value[1]
  member   = each.value[0]
}

resource "google_service_account_iam_member" "ssh" {
  for_each           = toset(var.ssh_members)
  service_account_id = google_service_account.vm.name
  role               = "roles/iam.serviceAccountUser"
  member             = each.value
}

# Code: uploaded from the local archive; the VM pulls it at boot.
resource "google_storage_bucket" "src" {
  name                        = "${var.project}-${var.name}-src"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true
  depends_on                  = [google_project_service.apis]
}

resource "google_storage_bucket_object" "src" {
  name   = "robin-${filemd5(var.source_archive)}.tar.gz"
  bucket = google_storage_bucket.src.name
  source = var.source_archive
}

resource "google_storage_bucket_iam_member" "vm_reads_src" {
  bucket = google_storage_bucket.src.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.vm.email}"
}

resource "google_compute_disk" "data" {
  name = "${var.name}-data"
  type = "pd-balanced"
  size = var.data_disk_gb
  zone = var.zone
}

resource "google_compute_instance" "vm" {
  name         = var.name
  machine_type = var.machine_type
  zone         = var.zone
  tags         = [var.name]

  boot_disk {
    initialize_params {
      image = "debian-cloud/debian-12"
      size  = 30
    }
  }

  attached_disk {
    source      = google_compute_disk.data.id
    device_name = "robin-data"
  }

  network_interface {
    subnetwork = google_compute_subnetwork.subnet.id
    # no access_config: no external IP
  }

  service_account {
    email  = google_service_account.vm.email
    scopes = ["cloud-platform"]
  }

  shielded_instance_config {
    enable_secure_boot = true
  }

  metadata = {
    enable-oslogin = "TRUE"
  }

  # A new code archive changes this script, which replaces the VM; the data disk is its own resource and stays.
  metadata_startup_script = templatefile("${path.module}/startup.sh.tftpl", {
    archive_url    = "gs://${google_storage_bucket.src.name}/${google_storage_bucket_object.src.name}"
    project        = var.project
    model_provider = var.model_provider
    key_secret     = var.gemini_api_key_secret
    install_sh     = file("${path.module}/../install.sh")
  })

  depends_on = [google_project_iam_member.vm, google_storage_bucket_iam_member.vm_reads_src, google_compute_router_nat.nat]
}
