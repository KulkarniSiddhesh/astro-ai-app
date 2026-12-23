targetScope = 'resourceGroup'

@description('Azure region for this single-region staging deployment.')
param location string = resourceGroup().location

@description('Environment name. This template is a staging baseline, not a multi-region production topology.')
@allowed([
  'dev'
  'staging'
])
param environmentName string = 'staging'

@description('Prebuilt AstroAI API container image, including tag or digest.')
param containerImage string

@description('Container registry hostname, for example ghcr.io.')
param registryServer string = 'ghcr.io'

param registryUsername string

@secure()
param registryPassword string

param dbAdminLogin string = 'astroadmin'

@secure()
param dbAdminPassword string

@secure()
param jwtSecretKey string

@secure()
param otpHmacSecret string

@secure()
param piiMasterKeyB64 string

param databaseName string = 'astro_ai'
param postgresSkuName string = 'Standard_B2ms'
param postgresStorageGb int = 32
param minReplicas int = 1
param maxReplicas int = 5

var suffix = uniqueString(resourceGroup().id)
var vnetName = 'vnet-astroai-${environmentName}'
var postgresName = 'psql-astroai-${suffix}'
var keyVaultName = 'kv-astroai-${suffix}'
var identityName = 'id-astroai-${environmentName}'
var appEnvironmentName = 'cae-astroai-${environmentName}'
var containerAppName = 'astroai-api-${environmentName}'
var logAnalyticsName = 'law-astroai-${environmentName}'
var postgresPrivateDnsName = 'private.postgres.database.azure.com'
var keyVaultPrivateDnsName = 'privatelink.vaultcore.azure.net'
var databaseUrl = 'postgresql://${dbAdminLogin}:${uriComponent(dbAdminPassword)}@${postgresName}.postgres.database.azure.com:5432/${databaseName}?sslmode=require'
var keyVaultSecretsUserRoleId = '4633458b-17de-408a-b874-0445c86b69e6'

resource logAnalytics 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: logAnalyticsName
  location: location
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: 30
    features: {
      enableLogAccessUsingOnlyResourcePermissions: true
    }
  }
}

resource vnet 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: vnetName
  location: location
  properties: {
    addressSpace: {
      addressPrefixes: [
        '10.30.0.0/16'
      ]
    }
  }
}

resource acaSubnet 'Microsoft.Network/virtualNetworks/subnets@2024-05-01' = {
  parent: vnet
  name: 'snet-container-apps'
  properties: {
    addressPrefix: '10.30.0.0/23'
    delegations: [
      {
        name: 'Microsoft.App-environments'
        properties: {
          serviceName: 'Microsoft.App/environments'
        }
      }
    ]
  }
}

resource postgresSubnet 'Microsoft.Network/virtualNetworks/subnets@2024-05-01' = {
  parent: vnet
  name: 'snet-postgres'
  properties: {
    addressPrefix: '10.30.2.0/24'
    delegations: [
      {
        name: 'Microsoft.DBforPostgreSQL-flexibleServers'
        properties: {
          serviceName: 'Microsoft.DBforPostgreSQL/flexibleServers'
        }
      }
    ]
  }
}

resource privateEndpointSubnet 'Microsoft.Network/virtualNetworks/subnets@2024-05-01' = {
  parent: vnet
  name: 'snet-private-endpoints'
  properties: {
    addressPrefix: '10.30.3.0/24'
    privateEndpointNetworkPolicies: 'Disabled'
  }
}

resource postgresPrivateDns 'Microsoft.Network/privateDnsZones@2020-06-01' = {
  name: postgresPrivateDnsName
  location: 'global'
}

resource postgresDnsLink 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2020-06-01' = {
  parent: postgresPrivateDns
  name: 'link-${vnetName}'
  location: 'global'
  properties: {
    virtualNetwork: {
      id: vnet.id
    }
    registrationEnabled: false
  }
}

resource keyVaultPrivateDns 'Microsoft.Network/privateDnsZones@2020-06-01' = {
  name: keyVaultPrivateDnsName
  location: 'global'
}

resource keyVaultDnsLink 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2020-06-01' = {
  parent: keyVaultPrivateDns
  name: 'link-${vnetName}'
  location: 'global'
  properties: {
    virtualNetwork: {
      id: vnet.id
    }
    registrationEnabled: false
  }
}

resource postgres 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: postgresName
  location: location
  sku: {
    name: postgresSkuName
    tier: 'Burstable'
  }
  properties: {
    version: '16'
    administratorLogin: dbAdminLogin
    administratorLoginPassword: dbAdminPassword
    storage: {
      storageSizeGB: postgresStorageGb
      autoGrow: 'Enabled'
    }
    backup: {
      backupRetentionDays: 7
      geoRedundantBackup: 'Disabled'
    }
    network: {
      delegatedSubnetResourceId: postgresSubnet.id
      privateDnsZoneArmResourceId: postgresPrivateDns.id
      publicNetworkAccess: 'Disabled'
    }
  }
  dependsOn: [
    postgresDnsLink
  ]
}

resource database 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2024-08-01' = {
  parent: postgres
  name: databaseName
  properties: {
    charset: 'UTF8'
    collation: 'en_US.utf8'
  }
}

resource keyVault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: keyVaultName
  location: location
  properties: {
    tenantId: subscription().tenantId
    sku: {
      family: 'A'
      name: 'standard'
    }
    enableRbacAuthorization: true
    enablePurgeProtection: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 90
    publicNetworkAccess: 'Disabled'
    networkAcls: {
      bypass: 'AzureServices'
      defaultAction: 'Deny'
    }
  }
}

resource keyVaultPrivateEndpoint 'Microsoft.Network/privateEndpoints@2024-05-01' = {
  name: 'pe-${keyVaultName}'
  location: location
  properties: {
    subnet: {
      id: privateEndpointSubnet.id
    }
    privateLinkServiceConnections: [
      {
        name: 'keyvault'
        properties: {
          privateLinkServiceId: keyVault.id
          groupIds: [
            'vault'
          ]
        }
      }
    ]
  }
}

resource keyVaultPrivateDnsGroup 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2024-05-01' = {
  parent: keyVaultPrivateEndpoint
  name: 'default'
  properties: {
    privateDnsZoneConfigs: [
      {
        name: 'keyvault'
        properties: {
          privateDnsZoneId: keyVaultPrivateDns.id
        }
      }
    ]
  }
}

resource appIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: identityName
  location: location
}

resource keyVaultSecretsRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(keyVault.id, appIdentity.id, keyVaultSecretsUserRoleId)
  scope: keyVault
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', keyVaultSecretsUserRoleId)
    principalId: appIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource databaseUrlSecret 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: keyVault
  name: 'database-url'
  properties: {
    value: databaseUrl
    contentType: 'text/plain'
  }
}

resource jwtSecret 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: keyVault
  name: 'jwt-secret-key'
  properties: {
    value: jwtSecretKey
    contentType: 'text/plain'
  }
}

resource otpHmacSecretResource 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: keyVault
  name: 'otp-hmac-secret'
  properties: {
    value: otpHmacSecret
    contentType: 'text/plain'
  }
}

resource piiKeySecret 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: keyVault
  name: 'pii-master-key-b64'
  properties: {
    value: piiMasterKeyB64
    contentType: 'text/plain'
  }
}

resource appEnvironment 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: appEnvironmentName
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logAnalytics.properties.customerId
        sharedKey: logAnalytics.listKeys().primarySharedKey
      }
    }
    vnetConfiguration: {
      infrastructureSubnetId: acaSubnet.id
      internal: false
    }
  }
}

resource containerApp 'Microsoft.App/containerApps@2024-03-01' = {
  name: containerAppName
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${appIdentity.id}': {}
    }
  }
  properties: {
    managedEnvironmentId: appEnvironment.id
    configuration: {
      activeRevisionsMode: 'Single'
      secrets: [
        {
          name: 'registry-password'
          value: registryPassword
        }
        {
          name: 'database-url'
          keyVaultUrl: '${keyVault.properties.vaultUri}secrets/database-url'
          identity: appIdentity.id
        }
        {
          name: 'jwt-secret-key'
          keyVaultUrl: '${keyVault.properties.vaultUri}secrets/jwt-secret-key'
          identity: appIdentity.id
        }
        {
          name: 'otp-hmac-secret'
          keyVaultUrl: '${keyVault.properties.vaultUri}secrets/otp-hmac-secret'
          identity: appIdentity.id
        }
        {
          name: 'pii-master-key-b64'
          keyVaultUrl: '${keyVault.properties.vaultUri}secrets/pii-master-key-b64'
          identity: appIdentity.id
        }
      ]
      registries: [
        {
          server: registryServer
          username: registryUsername
          passwordSecretRef: 'registry-password'
        }
      ]
      ingress: {
        external: true
        targetPort: 8080
        transport: 'auto'
        allowInsecure: false
      }
    }
    template: {
      containers: [
        {
          name: 'astroai-api'
          image: containerImage
          resources: {
            cpu: 1
            memory: '2Gi'
          }
          env: [
            {
              name: 'ENV'
              value: environmentName
            }
            {
              name: 'DATABASE_URL'
              secretRef: 'database-url'
            }
            {
              name: 'JWT_SECRET_KEY'
              secretRef: 'jwt-secret-key'
            }
            {
              name: 'OTP_HMAC_SECRET'
              secretRef: 'otp-hmac-secret'
            }
            {
              name: 'PII_MASTER_KEY_B64'
              secretRef: 'pii-master-key-b64'
            }
            {
              name: 'STRIPE_LIVE_API'
              value: '0'
            }
            {
              name: 'RAZORPAY_LIVE_API'
              value: '0'
            }
            {
              name: 'AI_DAILY_REQUEST_LIMIT'
              value: '20'
            }
            {
              name: 'OTEL_SERVICE_NAME'
              value: 'astroai-api'
            }
            {
              name: 'LOG_LEVEL'
              value: 'INFO'
            }
          ]
          probes: [
            {
              type: 'Readiness'
              httpGet: {
                path: '/healthz'
                port: 8080
                scheme: 'HTTP'
              }
              initialDelaySeconds: 20
              periodSeconds: 30
              timeoutSeconds: 5
              failureThreshold: 3
            }
            {
              type: 'Liveness'
              httpGet: {
                path: '/healthz'
                port: 8080
                scheme: 'HTTP'
              }
              initialDelaySeconds: 30
              periodSeconds: 30
              timeoutSeconds: 5
              failureThreshold: 3
            }
          ]
        }
      ]
      scale: {
        minReplicas: minReplicas
        maxReplicas: maxReplicas
      }
    }
  }
  dependsOn: [
    database
    keyVaultSecretsRole
    keyVaultPrivateDnsGroup
  ]
}

output appName string = containerApp.name
output appFqdn string = containerApp.properties.configuration.ingress.fqdn
output postgresServerName string = postgres.name
output postgresPrivateFqdn string = postgres.properties.fullyQualifiedDomainName
output keyVaultName string = keyVault.name
output appManagedIdentityPrincipalId string = appIdentity.properties.principalId
