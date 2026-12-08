import { Navbar } from '@/components/navbar'

export default function CreditsPage() {
  return (
    <>
      <Navbar />
      <main className="container mx-auto max-w-3xl px-4 py-12 space-y-6">
        <h1 className="text-2xl font-bold">关于与来源</h1>
        <p className="text-muted-foreground">慕语 CineWhisper 是个人非商业对话式电影推荐项目，原名 MovieAGI。通过对话表达观影偏好，结合用户记忆、电影检索与多路候选推荐，找到下一部想看的电影。</p>
        <p className="text-muted-foreground">电影海报由 TMDB 提供，下载到本地后用于展示；缺少海报的电影显示默认图片。</p>
        <a href="https://www.themoviedb.org" target="_blank" rel="noreferrer" className="inline-block">
          {/* Official, unmodified attribution logo. */}
          <img src="/tmdb-logo.svg" alt="TMDB" width={120} height={16} />
        </a>
        <p>This product uses the TMDB API but is not endorsed or certified by TMDB.</p>
        <p className="text-sm text-muted-foreground">海报路径来自公开的电影元数据集。海报版权归相应权利人所有，数据集的许可不代表海报本身属于公共领域。</p>
        <ul className="list-disc pl-5 space-y-2 text-sm">
          <li><a className="underline" href="https://www.kaggle.com/datasets/asaniczka/tmdb-movies-dataset-2023-930k-movies" target="_blank" rel="noreferrer">Full TMDB Movies Dataset</a></li>
          <li><a className="underline" href="https://www.kaggle.com/datasets/rounakbanik/the-movies-dataset" target="_blank" rel="noreferrer">The Movies Dataset</a></li>
          <li><a className="underline" href="https://developer.themoviedb.org/docs/faq" target="_blank" rel="noreferrer">TMDB 使用与来源说明</a></li>
        </ul>
      </main>
    </>
  )
}
