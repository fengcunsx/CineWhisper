package config

import (
	"fmt"
	"os"
	"strconv"
	"strings"
)

// Config holds all configuration for the application
type Config struct {
	// Server
	ServerPort string
	TLSCert    string
	TLSKey     string

	// Database - Movies
	MoviesDBHost     string
	MoviesDBUser     string
	MoviesDBPassword string
	MoviesDBName     string
	MoviesDBPort     string

	// Database - Agent
	AgentDBHost     string
	AgentDBUser     string
	AgentDBPassword string
	AgentDBName     string
	AgentDBPort     string

	// JWT
	JWTSecret         string
	JWTExpiryHours    int
	RefreshSecret     string
	RefreshExpiryDays int

	// gRPC
	GRPCAddress        string
	GRPCTimeoutSeconds int

	// CORS
	CORSOrigins []string

	// Data files
	DataPath string

	// Redis
	RedisHost     string
	RedisPort     string
	RedisPassword string
	RedisDB       int
}

var cfg *Config

// Load reads configuration from environment variables with defaults
func Load() (*Config, error) {
	loaded := &Config{
		ServerPort: getEnv("SERVER_PORT", "8080"),
		TLSCert:    getEnv("TLS_CERT", ""),
		TLSKey:     getEnv("TLS_KEY", ""),

		MoviesDBHost:     getEnv("MOVIES_DB_HOST", "127.0.0.1"),
		MoviesDBUser:     getEnv("MOVIES_DB_USER", "postgres"),
		MoviesDBPassword: getEnv("MOVIES_DB_PASSWORD", ""),
		MoviesDBName:     getEnv("MOVIES_DB_NAME", "movies"),
		MoviesDBPort:     getEnv("MOVIES_DB_PORT", "5432"),

		AgentDBHost:     getEnv("AGENT_DB_HOST", "127.0.0.1"),
		AgentDBUser:     getEnv("AGENT_DB_USER", "postgres"),
		AgentDBPassword: getEnv("AGENT_DB_PASSWORD", ""),
		AgentDBName:     getEnv("AGENT_DB_NAME", "agent"),
		AgentDBPort:     getEnv("AGENT_DB_PORT", "5432"),

		JWTSecret:         getEnv("JWT_SECRET", ""),
		JWTExpiryHours:    getEnvInt("JWT_EXPIRY_HOURS", 7),
		RefreshSecret:     getEnv("JWT_REFRESH_SECRET", ""),
		RefreshExpiryDays: getEnvInt("JWT_REFRESH_EXPIRY_DAYS", 7),

		GRPCAddress:        getEnv("GRPC_ADDRESS", "localhost:50051"),
		GRPCTimeoutSeconds: getEnvInt("GRPC_TIMEOUT_SECONDS", 300),

		CORSOrigins: []string{"http://localhost:3000"},

		DataPath: getEnv("DATA_PATH", "E:/data/"),

		RedisHost:     getEnv("REDIS_HOST", "127.0.0.1"),
		RedisPort:     getEnv("REDIS_PORT", "6379"),
		RedisPassword: getEnv("REDIS_PASSWORD", ""),
		RedisDB:       getEnvInt("REDIS_DB", 0),
	}

	if strings.TrimSpace(loaded.JWTSecret) == "" || strings.TrimSpace(loaded.RefreshSecret) == "" {
		return nil, fmt.Errorf("JWT_SECRET and JWT_REFRESH_SECRET must be set")
	}

	cfg = loaded
	return cfg, nil
}

// Get returns the loaded config (must call Load first)
func Get() *Config {
	return cfg
}

// GetMoviesDSN returns the PostgreSQL DSN for movies database
func (c *Config) GetMoviesDSN() string {
	return fmt.Sprintf("host=%s user=%s password=%s dbname=%s port=%s",
		c.MoviesDBHost, c.MoviesDBUser, c.MoviesDBPassword, c.MoviesDBName, c.MoviesDBPort)
}

// GetAgentDSN returns the PostgreSQL DSN for agent database
func (c *Config) GetAgentDSN() string {
	return fmt.Sprintf("host=%s user=%s password=%s dbname=%s port=%s",
		c.AgentDBHost, c.AgentDBUser, c.AgentDBPassword, c.AgentDBName, c.AgentDBPort)
}

// GetJWTSecret returns JWT secret as byte slice
func (c *Config) GetJWTSecret() []byte {
	return []byte(c.JWTSecret)
}

// GetRefreshSecret returns refresh token secret as byte slice
func (c *Config) GetRefreshSecret() []byte {
	return []byte(c.RefreshSecret)
}

// GetRedisAddr returns the Redis address
func (c *Config) GetRedisAddr() string {
	return fmt.Sprintf("%s:%s", c.RedisHost, c.RedisPort)
}

func getEnv(key, defaultVal string) string {
	if val := os.Getenv(key); val != "" {
		return val
	}
	return defaultVal
}

func getEnvInt(key string, defaultVal int) int {
	if val := os.Getenv(key); val != "" {
		if intVal, err := strconv.Atoi(val); err == nil {
			return intVal
		}
	}
	return defaultVal
}
