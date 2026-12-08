package static

var jwtSecret []byte
var refreshSecret []byte

// InitSecrets initializes secrets from config
func InitSecrets(jwt, refresh []byte) {
	jwtSecret = jwt
	refreshSecret = refresh
}

// GetSecret returns the JWT secret
func GetSecret() []byte {
	return jwtSecret
}

// GetRefreshSecret returns the refresh token secret
func GetRefreshSecret() []byte {
	return refreshSecret
}
