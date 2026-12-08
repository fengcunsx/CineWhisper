package movie

import (
	"context"
	"fmt"
	"log"
	"math"
	"strconv"

	"movieAGI/go_backend/models/movies"
	"movieAGI/go_backend/redis"
)

const (
	BloomKey     = "movie:bloom"
	BloomSizeKey = "movie:bloom:size" // 已添加的元素数量
)

// BloomFilter 布隆过滤器实现
// 使用 Redis String 存储位数组，内存友好
// 对于 27K 电影，误判率 1% 只需要约 26KB
type BloomFilter struct {
	size      uint64  // 位数组大小
	hashCount uint64  // hash 函数数量
	expected  uint64  // 预期元素数量
	falseRate float64 // 误判率
}

// NewBloomFilter 创建布隆过滤器
// expected: 预期元素数量
// falseRate: 误判率 (0.0 - 1.0)
func NewBloomFilter(expected int, falseRate float64) *BloomFilter {
	// 计算最优位数组大小
	// m = -n * ln(p) / (ln(2)^2)
	m := float64(expected) * -math.Log(falseRate) / (math.Log(2) * math.Log(2))
	size := uint64(math.Ceil(m))

	// 计算最优 hash 函数数量
	// k = (m/n) * ln(2)
	k := (float64(size) / float64(expected)) * math.Log(2)
	hashCount := uint64(math.Ceil(k))

	return &BloomFilter{
		size:      size,
		hashCount: hashCount,
		expected:  uint64(expected),
		falseRate: falseRate,
	}
}

// Add 添加元素到布隆过滤器
func (b *BloomFilter) Add(ctx context.Context, item int) error {
	client := redis.GetClient()
	if client == nil {
		return nil
	}

	// 计算所有 hash 值
	hashes := b.getHashes(item)

	pipe := client.Pipeline()
	for _, hash := range hashes {
		bit := hash % b.size
		pipe.SetBit(ctx, BloomKey, int64(bit), 1)
	}
	pipe.Incr(ctx, BloomSizeKey)
	_, err := pipe.Exec(ctx)
	return err
}

// MayExist 检查元素是否可能存在
// 返回 true: 可能存在 (不一定是真阳性)
// 返回 false: 一定不存在
func (b *BloomFilter) MayExist(ctx context.Context, item int) bool {
	client := redis.GetClient()
	if client == nil {
		return true // Redis 不可用时，默认返回可能存在
	}

	// 检查布隆过滤器是否已初始化（通过 BloomSizeKey 判断）
	size, err := client.Get(ctx, BloomSizeKey).Int64()
	if err != nil || size == 0 {
		return true // 布隆过滤器未初始化或为空，允许查询继续
	}

	// 计算所有 hash 值
	hashes := b.getHashes(item)

	for _, hash := range hashes {
		bit := hash % b.size
		val, err := client.GetBit(ctx, BloomKey, int64(bit)).Result()
		if err != nil || val == 0 {
			return false // 一定不存在
		}
	}

	return true // 可能存在
}

// AddBatch 批量添加
func (b *BloomFilter) AddBatch(ctx context.Context, items []int) error {
	client := redis.GetClient()
	if client == nil {
		return nil
	}

	pipe := client.Pipeline()
	for _, item := range items {
		hashes := b.getHashes(item)
		for _, hash := range hashes {
			bit := hash % b.size
			pipe.SetBit(ctx, BloomKey, int64(bit), 1)
		}
	}
	pipe.IncrBy(ctx, BloomSizeKey, int64(len(items)))
	_, err := pipe.Exec(ctx)
	return err
}

// Clear 清空布隆过滤器
func (b *BloomFilter) Clear(ctx context.Context) error {
	client := redis.GetClient()
	if client == nil {
		return nil
	}

	return client.Del(ctx, BloomKey, BloomSizeKey).Err()
}

// Rebuild 从数据库重建布隆过滤器
func (b *BloomFilter) Rebuild(ctx context.Context) error {
	client := redis.GetClient()
	if client == nil {
		log.Println("[BloomFilter] Redis client is nil!")
		return fmt.Errorf("redis client is nil")
	}

	log.Println("[BloomFilter] Rebuilding from database...")

	// 清空旧的
	if err := b.Clear(ctx); err != nil {
		return err
	}

	// 从 PG 读取所有有效的 movie_id
	var ids []int
	err := movies.DefaultDB.WithContext(ctx).
		Table("moviedetails").
		Pluck("id", &ids).Error
	if err != nil {
		return err
	}

	log.Printf("[BloomFilter] Adding %d movie IDs to bloom filter", len(ids))

	// 分批添加
	batchSize := 1000
	for i := 0; i < len(ids); i += batchSize {
		end := i + batchSize
		if end > len(ids) {
			end = len(ids)
		}
		if err := b.AddBatch(ctx, ids[i:end]); err != nil {
			log.Printf("[BloomFilter] Error adding batch: %v", err)
		}
	}

	log.Println("[BloomFilter] Rebuild completed")
	return nil
}

// getHashes 计算 item 的所有 hash 值
// 使用双重 hash 方法避免重复：h(i) = h1 + i*h2
func (b *BloomFilter) getHashes(item int) []uint64 {
	hashes := make([]uint64, b.hashCount)

	// 生成两个不同的基础 hash
	h1 := fnvHash(item)
	h2 := fnvHash(item ^ 0xdeadbeef) // 用不同的盐值确保 h2 != 0

	// 双重 hash: h(i) = h1 + i*h2
	for i := uint64(0); i < b.hashCount; i++ {
		hashes[i] = h1 + i*h2
	}

	return hashes
}

// fnvHash FNV-1a hash
func fnvHash(item int) uint64 {
	hash := uint64(14695981039346656037) // FNV offset basis
	for i := 0; i < 8; i++ {
		hash ^= uint64((item >> (i * 8)) & 0xFF)
		hash *= 1099511628211 // FNV prime
	}
	return hash
}

// DefaultBloomFilter 创建默认配置的布隆过滤器
// 27K 电影，0.01 误判率
func DefaultBloomFilter() *BloomFilter {
	return NewBloomFilter(30000, 0.01)
}

// BloomCache 布隆过滤器缓存接口实现
type BloomCache struct {
	filter *BloomFilter
}

// NewBloomCache 创建布隆过滤器缓存
func NewBloomCache() *BloomCache {
	return &BloomCache{
		filter: DefaultBloomFilter(),
	}
}

// MayExist 检查元素是否可能存在
func (b *BloomCache) MayExist(movieID int) bool {
	return b.filter.MayExist(context.Background(), movieID)
}

// Rebuild 重建布隆过滤器
func (b *BloomCache) Rebuild(ctx context.Context) error {
	return b.filter.Rebuild(ctx)
}

// Add 添加元素
func (b *BloomCache) Add(ctx context.Context, movieID int) error {
	return b.filter.Add(ctx, movieID)
}

// AddBatch 批量添加
func (b *BloomCache) AddBatch(ctx context.Context, movieIDs []int) error {
	return b.filter.AddBatch(ctx, movieIDs)
}

// Clear 清空
func (b *BloomCache) Clear(ctx context.Context) error {
	return b.filter.Clear(ctx)
}

// itoa helper
func itoaBloom(i int) string {
	return strconv.Itoa(i)
}
