package session

import (
	"context"
	"log"
	"strconv"

	"movieAGI/go_backend/models/agent"
	"movieAGI/go_backend/models/agent/src"
	"movieAGI/go_backend/redis"
)

const (
	SessionNextKeyPrefix = "user:session:next:"
)

// Allocator Session ID 分配器
type Allocator struct{}

// NewAllocator 创建分配器
func NewAllocator() *Allocator {
	return &Allocator{}
}

// key 生成 Redis key
func (a *Allocator) key(userID string) string {
	return SessionNextKeyPrefix + userID
}

// Alloc 分配一个新的 session ID
// 使用 Redis INCR 原子递增
func (a *Allocator) Alloc(ctx context.Context, userID string) (int64, error) {
	client := redis.GetClient()
	if client == nil {
		// Redis 不可用，降级到 PG
		log.Printf("[Session] Redis unavailable, falling back to PG for userID=%s", userID)
		return a.restoreFromPG(ctx, userID)
	}

	key := a.key(userID)

	// 尝试 INCR
	newID, err := client.Incr(ctx, key).Result()
	if err != nil {
		log.Printf("[Session] Redis INCR failed: %v, falling back to PG for userID=%s", err, userID)
		return a.restoreFromPG(ctx, userID)
	}

	log.Printf("[Session] Allocated sessionID=%d for userID=%s", newID, userID)

	// 异步写回 PG 作为备份
	go a.backupToPG(context.Background(), userID, newID)

	return newID, nil
}

// GetNext 获取当前下一个可用的 session ID（不递增）
func (a *Allocator) GetNext(ctx context.Context, userID string) (int64, error) {
	client := redis.GetClient()
	if client == nil {
		return a.restoreFromPG(ctx, userID)
	}

	key := a.key(userID)
	val, err := client.Get(ctx, key).Result()
	if err != nil {
		// key 不存在，从 PG 恢复
		log.Printf("[Session] Key not found in Redis: %s, restoring from PG", key)
		return a.restoreFromPG(ctx, userID)
	}

	log.Printf("[Session] GetNext for userID=%s: %s", userID, val)
	return strconv.ParseInt(val, 10, 64)
}

// Restore 从 PG 恢复 session ID 到 Redis
// 如果 Redis 中没有，则从 PG 获取最大值并设置
func (a *Allocator) Restore(ctx context.Context, userID string) (int64, error) {
	client := redis.GetClient()
	if client == nil {
		return a.restoreFromPG(ctx, userID)
	}

	key := a.key(userID)

	// 检查 Redis 中是否已有
	exists, err := client.Exists(ctx, key).Result()
	if err != nil {
		return a.restoreFromPG(ctx, userID)
	}

	if exists > 0 {
		// 已存在，直接返回当前值
		return a.GetNext(ctx, userID)
	}

	// 从 PG 获取最大值
	maxID, err := a.restoreFromPG(ctx, userID)
	if err != nil {
		return -1, err
	}

	// 设置到 Redis
	err = client.Set(ctx, key, maxID, 0).Err()
	if err != nil {
		return -1, err
	}

	return maxID, nil
}

// restoreFromPG 从 PG 获取用户最大 session_id
func (a *Allocator) restoreFromPG(ctx context.Context, userID string) (int64, error) {
	maxSession, err := src.GetMaxSessionID(userID, agent.DefaultDB, ctx)
	if err != nil {
		return -1, err
	}

	// 如果没有 session，从 0 开始
	if maxSession < 0 {
		maxSession = 0
	}

	return int64(maxSession), nil
}

// backupToPG 异步将 session ID 写回 PG（备份）
func (a *Allocator) backupToPG(ctx context.Context, userID string, sessionID int64) {
	// 这里不需要立即写回 PG，因为 PG 已经有 theme 表记录
	// 这个方法可以作为 checkpoint 或灾备使用
	// 目前保留为空，未来可以根据需要实现
}

// Delete 删除用户的 session 缓存（当用户删除时调用）
func (a *Allocator) Delete(ctx context.Context, userID string) error {
	client := redis.GetClient()
	if client == nil {
		return nil
	}

	key := a.key(userID)
	return client.Del(ctx, key).Err()
}