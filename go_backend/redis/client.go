package redis

import (
	"context"
	"fmt"
	"time"

	"movieAGI/go_backend/config"

	"github.com/redis/go-redis/v9"
)

var client *redis.Client

// Init creates a Redis client with connection pool
func Init(cfg *config.Config) error {
	client = redis.NewClient(&redis.Options{
		Addr:     cfg.GetRedisAddr(),
		Password: cfg.RedisPassword,
		DB:       cfg.RedisDB,
		PoolSize: 100, // connection pool size
	})

	// Test connection
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()

	if err := client.Ping(ctx).Err(); err != nil {
		return fmt.Errorf("redis connection failed: %w", err)
	}

	return nil
}

// GetClient returns the Redis client
func GetClient() *redis.Client {
	return client
}

// Close closes the Redis connection
func Close() error {
	if client != nil {
		return client.Close()
	}
	return nil
}

// Set stores a key-value pair with optional expiration
func Set(ctx context.Context, key string, value interface{}, expiration time.Duration) error {
	return client.Set(ctx, key, value, expiration).Err()
}

// Get retrieves a value by key
func Get(ctx context.Context, key string) (string, error) {
	return client.Get(ctx, key).Result()
}

// Delete removes a key
func Delete(ctx context.Context, key string) error {
	return client.Del(ctx, key).Err()
}

// Exists checks if a key exists
func Exists(ctx context.Context, key string) (bool, error) {
	result, err := client.Exists(ctx, key).Result()
	return result > 0, err
}

// SetNX sets a key only if it doesn't exist (for distributed locks)
func SetNX(ctx context.Context, key string, value interface{}, expiration time.Duration) (bool, error) {
	return client.SetNX(ctx, key, value, expiration).Result()
}

// Incr increments a counter
func Incr(ctx context.Context, key string) (int64, error) {
	return client.Incr(ctx, key).Result()
}

// Decr decrements a counter
func Decr(ctx context.Context, key string) (int64, error) {
	return client.Decr(ctx, key).Result()
}

// Expire sets a key's expiration
func Expire(ctx context.Context, key string, expiration time.Duration) error {
	return client.Expire(ctx, key, expiration).Err()
}

// TTL returns the remaining time to live of a key
func TTL(ctx context.Context, key string) (time.Duration, error) {
	return client.TTL(ctx, key).Result()
}

// HSet sets a hash field
func HSet(ctx context.Context, key, field string, value interface{}) error {
	return client.HSet(ctx, key, field, value).Err()
}

// HGet retrieves a hash field
func HGet(ctx context.Context, key, field string) (string, error) {
	return client.HGet(ctx, key, field).Result()
}

// HGetAll retrieves all hash fields
func HGetAll(ctx context.Context, key string) (map[string]string, error) {
	return client.HGetAll(ctx, key).Result()
}

// HDel deletes hash fields
func HDel(ctx context.Context, key string, fields ...string) error {
	return client.HDel(ctx, key, fields...).Err()
}

// HExists checks if a hash field exists
func HExists(ctx context.Context, key, field string) (bool, error) {
	result, err := client.HExists(ctx, key, field).Result()
	return result, err
}

// LPush pushes a value to the left of a list
func LPush(ctx context.Context, key string, values ...interface{}) error {
	return client.LPush(ctx, key, values...).Err()
}

// RPush pushes a value to the right of a list
func RPush(ctx context.Context, key string, values ...interface{}) error {
	return client.RPush(ctx, key, values...).Err()
}

// LRange retrieves a range of elements from a list
func LRange(ctx context.Context, key string, start, stop int64) ([]string, error) {
	return client.LRange(ctx, key, start, stop).Result()
}

// LPop removes and returns the left element
func LPop(ctx context.Context, key string) (string, error) {
	return client.LPop(ctx, key).Result()
}

// RPop removes and returns the right element
func RPop(ctx context.Context, key string) (string, error) {
	return client.RPop(ctx, key).Result()
}

// SAdd adds a member to a set
func SAdd(ctx context.Context, key string, members ...interface{}) error {
	return client.SAdd(ctx, key, members...).Err()
}

// SMembers retrieves all members of a set
func SMembers(ctx context.Context, key string) ([]string, error) {
	return client.SMembers(ctx, key).Result()
}

// SIsMember checks if a value is a member of a set
func SIsMember(ctx context.Context, key string, member interface{}) (bool, error) {
	return client.SIsMember(ctx, key, member).Result()
}

// SRem removes a member from a set
func SRem(ctx context.Context, key string, members ...interface{}) error {
	return client.SRem(ctx, key, members...).Err()
}

// ZAdd adds a member to a sorted set with score
func ZAdd(ctx context.Context, key string, members ...redis.Z) error {
	return client.ZAdd(ctx, key, members...).Err()
}

// ZRange retrieves a range of members from a sorted set
func ZRange(ctx context.Context, key string, start, stop int64) ([]string, error) {
	return client.ZRange(ctx, key, start, stop).Result()
}

// ZRevRange retrieves a range of members from a sorted set in descending order
func ZRevRange(ctx context.Context, key string, start, stop int64) ([]string, error) {
	return client.ZRevRange(ctx, key, start, stop).Result()
}

// ZScore returns the score of a member
func ZScore(ctx context.Context, key string, member string) (float64, error) {
	return client.ZScore(ctx, key, member).Result()
}

// ZRem removes a member from a sorted set
func ZRem(ctx context.Context, key string, members ...interface{}) error {
	return client.ZRem(ctx, key, members...).Err()
}
