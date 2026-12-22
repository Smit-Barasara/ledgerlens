variable "aws_region" {
  type    = string
  default = "ap-south-1"
}

variable "s3_bucket_name" {
  type        = string
  description = "Globally unique private S3 bucket name for invoices and backups."
}

variable "ami_id" {
  type        = string
  description = "Ubuntu 24.04 LTS AMI ID in ap-south-1."
}

variable "instance_type" {
  type    = string
  default = "t3.medium"
}
