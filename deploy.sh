#!/usr/bin/env bash
# 냉장고 지킴이 Azure 배포 스크립트
# 사용법: az login 후 ./deploy.sh
# 비밀번호·키는 실행 중에 만들어 로컬 .env(Git 제외)와 Azure 앱 설정에만 저장한다.
set -euo pipefail
export PYTHONWARNINGS=ignore

RG=rg-fridgekeeper
LOC=koreacentral
SUFFIX=${SUFFIX:-$(LC_ALL=C tr -dc a-z0-9 </dev/urandom | head -c 5)}
SQL_SERVER=fk-sql-$SUFFIX
SQL_DB=fridgedb
SQL_ADMIN=fkadmin
STORAGE=fkstore$SUFFIX
ACR=fkacr$SUFFIX
PLAN=fk-plan
WEBAPP=fridgekeeper-$SUFFIX
FUNCAPP=fk-func-$SUFFIX
OPENAI=fk-openai-$SUFFIX
OPENAI_MODEL=gpt-4.1-mini
OPENAI_MODEL_VERSION=2025-04-14

echo "== 0. 리소스 공급자 등록 =="
for p in Microsoft.Sql Microsoft.Storage Microsoft.ContainerRegistry Microsoft.Web Microsoft.CognitiveServices Microsoft.App; do
  az provider register -n $p --wait
done

echo "== 1. 리소스 그룹 =="
az group create -n $RG -l $LOC -o none

echo "== 2. Azure SQL Database (무료 제공 서버리스) =="
SQL_PASSWORD="Fk$(LC_ALL=C tr -dc A-Za-z0-9 </dev/urandom | head -c 20)!9"
az sql server create -g $RG -n $SQL_SERVER -l $LOC -u $SQL_ADMIN -p "$SQL_PASSWORD" -o none
az sql db create -g $RG -s $SQL_SERVER -n $SQL_DB \
  --edition GeneralPurpose --family Gen5 --capacity 2 --compute-model Serverless \
  --use-free-limit --free-limit-exhaustion-behavior AutoPause -o none
# Azure 서비스(Web App, Functions)에서의 접속 허용 + 현재 PC IP 허용(로컬 테스트용)
az sql server firewall-rule create -g $RG -s $SQL_SERVER -n AllowAzureServices \
  --start-ip-address 0.0.0.0 --end-ip-address 0.0.0.0 -o none
MYIP=$(curl -s https://api.ipify.org)
az sql server firewall-rule create -g $RG -s $SQL_SERVER -n LocalDev \
  --start-ip-address "$MYIP" --end-ip-address "$MYIP" -o none
DATABASE_URL="mssql+pymssql://$SQL_ADMIN:$SQL_PASSWORD@$SQL_SERVER.database.windows.net/$SQL_DB"

echo "== 3. Storage Account (Blob) =="
az storage account create -g $RG -n $STORAGE -l $LOC --sku Standard_LRS --kind StorageV2 \
  --allow-blob-public-access false --min-tls-version TLS1_2 -o none
STORAGE_CONN=$(az storage account show-connection-string -g $RG -n $STORAGE --query connectionString -o tsv)
az storage container create -n ingredient-photos --connection-string "$STORAGE_CONN" -o none

echo "== 4. Azure OpenAI =="
az cognitiveservices account create -g $RG -n $OPENAI -l $LOC --kind OpenAI --sku S0 \
  --custom-domain $OPENAI -o none
az cognitiveservices account deployment create -g $RG -n $OPENAI \
  --deployment-name $OPENAI_MODEL --model-name $OPENAI_MODEL --model-version $OPENAI_MODEL_VERSION \
  --model-format OpenAI --sku-name GlobalStandard --sku-capacity 10 -o none
OPENAI_ENDPOINT=$(az cognitiveservices account show -g $RG -n $OPENAI --query properties.endpoint -o tsv)
OPENAI_KEY=$(az cognitiveservices account keys list -g $RG -n $OPENAI --query key1 -o tsv)

echo "== 로컬 .env 저장 (Git 제외) =="
cat > .env <<EOF
DATABASE_URL=$DATABASE_URL
AZURE_STORAGE_CONNECTION_STRING=$STORAGE_CONN
AZURE_STORAGE_CONTAINER=ingredient-photos
AZURE_OPENAI_ENDPOINT=$OPENAI_ENDPOINT
AZURE_OPENAI_API_KEY=$OPENAI_KEY
AZURE_OPENAI_DEPLOYMENT=$OPENAI_MODEL
AZURE_OPENAI_API_VERSION=2024-10-21
EOF
chmod 600 .env

echo "== 5. Container Registry + 이미지 push =="
az acr create -g $RG -n $ACR -l $LOC --sku Basic --admin-enabled true -o none
az acr login -n $ACR
docker build --platform linux/amd64 -t $ACR.azurecr.io/fridgekeeper:latest .
docker push $ACR.azurecr.io/fridgekeeper:latest

echo "== 6. App Service Plan + Web App for Containers =="
az appservice plan create -g $RG -n $PLAN -l $LOC --is-linux --sku B1 -o none
ACR_USER=$(az acr credential show -n $ACR --query username -o tsv)
ACR_PASS=$(az acr credential show -n $ACR --query "passwords[0].value" -o tsv)
az webapp create -g $RG -p $PLAN -n $WEBAPP \
  --container-image-name $ACR.azurecr.io/fridgekeeper:latest \
  --container-registry-url https://$ACR.azurecr.io \
  --container-registry-user "$ACR_USER" --container-registry-password "$ACR_PASS" -o none
az webapp config appsettings set -g $RG -n $WEBAPP -o none --settings \
  WEBSITES_PORT=8000 \
  DATABASE_URL="$DATABASE_URL" \
  AZURE_STORAGE_CONNECTION_STRING="$STORAGE_CONN" \
  AZURE_STORAGE_CONTAINER=ingredient-photos \
  AZURE_OPENAI_ENDPOINT="$OPENAI_ENDPOINT" \
  AZURE_OPENAI_API_KEY="$OPENAI_KEY" \
  AZURE_OPENAI_DEPLOYMENT=$OPENAI_MODEL \
  AZURE_OPENAI_API_VERSION=2024-10-21
az webapp config set -g $RG -n $WEBAPP --web-sockets-enabled true --always-on true -o none
az webapp update -g $RG -n $WEBAPP --https-only true -o none

echo "== 7. Azure Functions (Flex Consumption) =="
az functionapp create -g $RG -n $FUNCAPP --storage-account $STORAGE \
  --flexconsumption-location $LOC --runtime python --runtime-version 3.12 \
  --instance-memory 2048 --disable-app-insights true -o none
az functionapp config appsettings set -g $RG -n $FUNCAPP -o none --settings \
  DATABASE_URL="$DATABASE_URL" NOTIFY_DAYS=3
(cd functions && rm -f ../functions.zip && zip -qr ../functions.zip . -x 'local.settings.json*' -x '.venv/*' -x '__pycache__/*')
az functionapp deployment source config-zip -g $RG -n $FUNCAPP --src functions.zip --build-remote true
rm -f functions.zip

echo
echo "배포 완료"
echo "웹앱:      https://$WEBAPP.azurewebsites.net"
echo "Functions: $FUNCAPP"
echo "삭제:      az group delete -n $RG --yes"
