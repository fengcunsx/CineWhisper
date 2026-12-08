/** @type {import('next').NextConfig} */
const nextConfig = {
  // output: 'export',  // 动态模式，去掉静态导出
  trailingSlash: true,
  images: {
    unoptimized: true, // 禁用图片优化，避免 /_next/image 代理问题
    remotePatterns: [
      {
        protocol: 'https',
        hostname: 'images.unsplash.com',
      },
      {
        protocol: 'https',
        hostname: 'movie.douban.com',
      },
    ],
  },
}

export default nextConfig
