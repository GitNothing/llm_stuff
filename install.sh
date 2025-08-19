#!/bin/bash

# Exit immediately if a command exits with a non-zero status
set -e

# Instructions:
# 1. Save this script as install_docker.sh
# 2. Give it execute permission:
#    chmod +x install_docker.sh
# 3. Run the script:
#    ./install_docker.sh

# Update package list
echo "Updating package list..."
sudo apt update

# Install required packages
echo "Installing required packages..."
sudo apt install -y ca-certificates curl gnupg

# Add Docker’s official GPG key
echo "Adding Docker GPG key..."
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo tee /etc/apt/keyrings/docker.asc > /dev/null
sudo chmod a+r /etc/apt/keyrings/docker.asc

# Add Docker repository
echo "Adding Docker repository..."
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(lsb_release -cs) stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null

# Install Docker and Docker Compose
echo "Updating package list and installing Docker..."
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

# Enable and start Docker
echo "Enabling and starting Docker..."
sudo systemctl enable docker
sudo systemctl start docker

# Verify installation
echo "Verifying Docker installation..."
docker --version
docker compose version

echo "Docker installation complete!"

echo "Starting Docker Compose..."
docker compose up -d

sleep 5s

sudo ufw disable

sudo systemctl disable ufw

sudo reboot

echo "Node app deployment complete!"
