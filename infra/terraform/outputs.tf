output "instance" {
  value = google_compute_instance.vm.name
}

output "tunnel_command" {
  description = "Opens the UI at http://127.0.0.1:8000 on your machine."
  value       = "gcloud compute ssh ${google_compute_instance.vm.name} --project ${var.project} --zone ${var.zone} --tunnel-through-iap -- -N -L 8000:127.0.0.1:8000"
}

output "service_account" {
  value = google_service_account.vm.email
}
