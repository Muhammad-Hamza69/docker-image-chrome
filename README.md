- Create a repository in ECR, the name of the repository should be docker-images

# build a image
- docker build -t selenium-chrome-driver .

# 1. Tag your image
- docker tag selenium-chrome-driver <your amazon account id>.dkr.ecr.us-east-1.amazonaws.com/docker-images:v1.0.0

# 2. Authenticate
- aws ecr get-login-password --region us-east-1 | docker login --username AWS --password-stdin <your amazon account id>.dkr.ecr.us-east-1.amazonaws.com/docker-images

# 3. Push
- docker push <your amazon account id>.dkr.ecr.us-east-1.amazonaws.com/docker-images:v1.0.0

- i have set 2048 MB and 5 min execution 