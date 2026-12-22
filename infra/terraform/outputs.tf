output "instance_id" {
  value = aws_instance.app.id
}

output "public_ip" {
  value = aws_instance.app.public_ip
}

output "s3_bucket" {
  value = aws_s3_bucket.files.bucket
}
