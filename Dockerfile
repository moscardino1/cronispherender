# Use the official Microsoft Playwright image (Jammy = Ubuntu 22.04 = Python 3.10)
FROM mcr.microsoft.com/playwright:v1.43.1-jammy

# Set working directory
WORKDIR /app

# Install Python and pip
RUN apt-get update && apt-get install -y python3-pip python3-dev

# Copy requirements first for better caching
COPY requirements.txt .

# Install dependencies
RUN pip3 install --no-cache-dir -r requirements.txt

# Install Playwright browsers (Chrome specifically)
RUN playwright install chromium

# Copy the rest of the application
COPY . .

# Ensure the output directory exists
RUN mkdir -p output session

# Run the App (which starts both the web server and the bot)
CMD ["python3", "-u", "app.py"]
