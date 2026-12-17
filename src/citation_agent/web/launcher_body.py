"""启动台页面正文模板：内容与样式分离，占位符在渲染时替换。"""

BODY = r"""<nav class="nav"><div class="nav-inner">
  <a class="brand" href="#top"><span class="mark">CA</span><span>Citation Agent<em>学者引用影响力智能体</em></span></a>
  <span class="nav-links">
    <a href="#quickstart">命令行</a>
    <a href="#form-card">开始分析</a>
    <a href="#runs-card">运行记录</a>
    <a href="#artifacts">产出物</a>
    <a href="/settings.html">运行设置</a>
    <a href="/docs/methodology.md">口径文档</a>
  </span>
</div></nav>

<header class="hero" id="top">
  <div class="hero-inner">
    <div>
      <span class="kicker"><i></i>NLP 课程作业 · 端到端智能体</span>
      <h1>输入一位学者，<br>沿着引用链找出<span>真实影响力</span></h1>
      <div class="sub">运行时联网召回代表作与施引文献，逐条读正文、定位引用语境、判定引用性质，
        再把每条结论溯源回原文。没有本地预置语料，也没有预填结论。</div>
      <div class="badges">
        __LLM__
        <span class="badge">Python 3.12</span>
        <span class="badge ok">CI 全绿 · py3.10–3.12</span>
        <span class="badge">MIT License</span>
      </div>
      <div class="hero-actions">
        <a class="btn primary" href="#form-card">开始一次分析 →</a>
        __EXAMPLE__
        <a class="btn ghost" href="/docs/methodology.md" target="_blank" rel="noopener">口径与实现</a>
      </div>
    </div>
    <aside class="hero-steps">
      <div class="hero-steps-head">一轮运行会做什么<span>四个阶段，全程联网</span></div>
      <ol>
        <li><b>01</b><div><h3>召回代表作与施引文献</h3><p>多源交叉检索，不读本地预置语料</p></div></li>
        <li><b>02</b><div><h3>取全文并核对标题</h3><p>下载 PDF / TEI，标题对不上的不采信</p></div></li>
        <li><b>03</b><div><h3>定位引用语境</h3><p>截出原文短引，记页码、章节与字符区间</p></div></li>
        <li><b>04</b><div><h3>判定性质与身份核验</h3><p>分类、核同名，冲突保留不强行合并</p></div></li>
      </ol>
    </aside>
  </div>
</header>

<div class="stats"><div class="stats-inner">
  <div class="stat"><b>__SOURCECOUNT__</b><span>本轮启用数据源</span></div>
  <div class="stat"><b>8</b><span>引用性质类别</span></div>
  <div class="stat"><b>__RUNCOUNT__</b><span>已完成运行</span></div>
  <div class="stat"><b>__LASTEVID__</b><span>最近一次正文证据</span></div>
</div></div>

<main class="main">
  <section class="grid grid-a">
    <section class="card" id="form-card">
      <h2><span class="step">1</span>学者与调查范围</h2>
      <p class="lead">姓名必填；机构、主页、ORCID 至少给一项。给得越具体，同名消歧越稳。</p>
      <form onsubmit="return false">
        <div class="field">
          <label for="name">学者姓名 <span class="opt">必填</span></label>
          <input id="name" placeholder="填写姓名：中文或英文均可">
          <span class="tip">中文、英文、带中间名都可以</span>
        </div>
        <div class="field">
          <label for="affiliation">机构</label>
          <input id="affiliation" placeholder="填写机构：中文名或英文名">
          <span class="tip">用于排除同名作者</span>
        </div>
        <div class="field">
          <label for="homepage">主页 / 教师页 <span class="opt">可选</span></label>
          <input id="homepage" placeholder="https://...">
          <span class="tip">有教师页时作品列表召回更全</span>
        </div>
        <div class="field">
          <label for="orcid">ORCID <span class="opt">可选</span></label>
          <input id="orcid" placeholder="0000-0000-0000-0000">
          <span class="tip">最硬的身份锚点</span>
        </div>
        <div class="field">
          <label for="year_from">起始年份</label>
          <input id="year_from" type="number" min="1950" max="2030" placeholder="2015">
        </div>
        <div class="field">
          <label for="year_to">截止年份</label>
          <input id="year_to" type="number" min="1950" max="2030" placeholder="2026">
        </div>

        <div class="field wide pick-group">
          <div class="pick-head">
            <h3>代表作怎么选</h3>
            <p>三种口径互斥，留空即默认 6.0</p>
          </div>
          <div class="pick-grid">
            <div class="field">
              <label for="rmode">入选口径</label>
              <select id="rmode">
                <option value="score" selected>分数门槛以上</option>
                <option value="rank">分数前 N 名</option>
                <option value="band">分数自然断点</option>
              </select>
              <span class="tip">门槛口径不预设篇数，入选几篇由分数决定</span>
            </div>
            <div class="field">
              <label for="rcut">门槛值 / 篇数</label>
              <input id="rcut" type="number" step="0.01" min="0" max="30" placeholder="6.0（留空=6.0）">
              <span class="tip" id="rcut-tip">选"分数门槛"填分数；选"前 N 名"填篇数；自然断点不用填</span>
            </div>
            <div class="field">
              <label for="stab">稳定率门槛</label>
              <input id="stab" type="number" min="0" max="1" step="0.02" placeholder="0.66">
              <span class="tip">扰动后仍满足同一口径的比例；低于它的论文不入选</span>
            </div>
          </div>
        </div>

        __SOURCES__

        <details class="advanced">
          <summary>高级选项：署名词形、研究主题、高被引门槛、数据抓取方式</summary>
          <div class="inner">
            <div class="field">
              <label for="variants">其他署名词形 <span class="opt">逗号分隔</span></label>
              <input id="variants" placeholder="Zhang San, S. Zhang">
              <span class="tip">中文名常有英文署名，补上可减少漏检</span>
            </div>
            <div class="field">
              <label for="hindex">高被引门槛（h-index）</label>
              <input id="hindex" type="number" min="0" max="300" placeholder="40">
              <span class="tip">只影响"高被引引用者"标注</span>
            </div>
            <div class="field">
              <label for="cmode">数据抓取方式 <span class="opt">默认联网优先</span></label>
              <select id="cmode">
                <option value="network" selected>联网优先，失败时才用旧缓存</option>
                <option value="prefer-cache">缓存优先：有未过期缓存就不联网</option>
                <option value="off">纯联网：完全不读写缓存</option>
                <option value="cache-only">仅用缓存：不联网（断网演示用）</option>
              </select>
              <span class="tip">默认每次真实抓取；选"仅用缓存"时报告会注明本轮未联网，不能当真实运行提交</span>
            </div>
            <div class="field">
              <label for="lmode">判定调用 <span class="opt">默认命中缓存就用</span></label>
              <select id="lmode">
                <option value="auto" selected>命中缓存就用，未命中真调模型</option>
                <option value="cache-only">只用缓存，未命中按未核验降级</option>
              </select>
              <span class="tip">省搜索配额时：抓取选"仅用缓存" + 判定选"真调模型"，才能拿本地全文判出证据</span>
            </div>
            <div class="field wide">
              <label for="focus">研究主题关键词 <span class="opt">逗号分隔，可留空</span></label>
              <input id="focus" placeholder="language, dialogue, SQL, reasoning">
              <span class="tip">只用于同名论文的题目过滤，不参与代表作排序</span>
            </div>
            <div class="field wide">
              <label for="priority">重点引用者（可选） <span class="opt">逗号分隔，可留空</span></label>
              <input id="priority" placeholder="例：Dan Roth, Pascale Fung">
              <span class="tip">留空表示不预设名单；填写后其施引论文会在下载前按声望分前置</span>
            </div>
          </div>
        </details>

        <div class="actions">
          <button id="start" class="btn primary" type="button">
            <span class="spinner"></span><span id="start-label">开始分析</span>
          </button>
          <button id="fill" class="btn ghost" type="button">填入默认学者</button>
          <button id="clear" class="btn ghost" type="button">清空</button>
        </div>
      </form>
      <div id="hint-box" class="alert" style="display:none"></div>
    </section>

    <div class="rail">
      <section class="card" id="progress-card">
        <h2><span class="step">2</span>运行进度</h2>
        <p class="lead">后台任务实时计数；跑完直接从这里打开看板与报告。</p>
        <div class="progress-head">
          <span id="st-pill" class="pill"><span class="dot"></span>未开始</span>
          <span class="elapsed" id="elapsed" style="display:none"><span id="st-elapsed"></span></span>
        </div>
        <div class="bar" id="bar"><i></i></div>
        <div class="metrics">
          <div class="metric"><div class="k">候选判定</div><div class="v"><span id="st-decisions">0</span><span class="u">条</span></div></div>
          <div class="metric"><div class="k">正文证据</div><div class="v"><span id="st-evidence">0</span><span class="u">条</span></div></div>
          <div class="metric"><div class="k">调查范围</div><div class="v" id="st-range" style="font-size:14px">—</div></div>
        </div>
        <div id="result" class="result"></div>
        <details class="log-box">
          <summary><span>运行日志（末尾 4000 字符）</span><span class="t" style="color:#8b949e"></span></summary>
          <pre class="log" id="log">等待开始。这里会显示后台任务的标准输出。</pre>
        </details>
        <p class="foot-note">任务在后台进程里跑，关掉页面不影响；回到这里仍能看到进度与产物。</p>
      </section>
    </div>
  </section>

  <section class="grid grid-b">
    <section class="card" id="runs-card">
      <h2><span class="step">3</span>运行记录</h2>
      <p class="lead">同一目录下的看板与报告，都出自这一轮抓取。</p>
      <div class="table-wrap">
        <table class="runs"><thead><tr><th>运行目录</th><th>时间</th><th>证据</th><th>页面</th></tr></thead>
          <tbody id="runs-body">__ROWS__</tbody></table>
      </div>
    </section>

    <section class="card" id="artifacts">
      <h2><span class="step">i</span>一轮跑完得到什么</h2>
      <p class="lead">产物可直接复核，也可整段贴进报告。</p>
      <div class="artifacts">
        <div class="artifact"><b>dashboard.html</b><span>关系图、打分、证据原文</span></div>
        <div class="artifact"><b>report.md / .html</b><span>结论文字版</span></div>
        <div class="artifact"><b>evidence.json / .csv</b><span>结构化证据，可校验</span></div>
        <div class="artifact"><b>decisions.jsonl</b><span>筛选与判定留痕</span></div>
      </div>
    </section>
  </section>

  <div class="notes">
    <div class="note"><b>运行时抓取</b><span>候选论文、施引文献、PDF 全文都在这一轮现场获取；接口挂了就记失败原因，不拿旧数据顶替。</span></div>
    <div class="note"><b>逐条可回查</b><span>每条证据带页码、章节、原文短引；短引逐字回核，点开就是施引论文原文。</span></div>
    <div class="note"><b>多源交叉核验</b><span>身份用 ORCID 与机构对齐，引用意图与 h-index 作旁证；冲突时保留分歧，不强行合并。</span></div>
  <section class="card cli-card" id="quickstart">
    <h2>命令行运行</h2>
    <p class="lead">不想开页面时用这四条命令；页面生成的 config 同样能用。</p>
    <div class="cli">
      <div class="cli-bar"><span>bash / PowerShell</span>
        <button class="copy" type="button" data-copy="pip install -r requirements.txt">复制</button>
      </div>
      <pre><span class="c"># 1 安装依赖（Python 3.10+）</span>
pip install -r requirements.txt

<span class="c"># 2 填接口密钥：模型服务 / OpenAlex / GitHub</span>
cp .env.example .env

<span class="c"># 3 跑一位学者（config 由启动台生成，也可自己写）</span>
python -m citation_agent run \
  --config configs/&lt;学者&gt;.yaml \
  --corpus online \
  --out outputs/&lt;名字&gt;

<span class="c"># 4 起本地服务，浏览器里看看板与缓存</span>
open_dashboard.bat</pre>
    </div>
  </section>
</main>

<footer>
  <span>缓存只存程序自己抓到的接口响应与论文原文，检索与判定每轮重做。</span>
  <span class="sep">·</span>
  <a href="/docs/methodology.md">口径与实现</a>
  <span class="sep">·</span>
  <a href="/launcher.html">刷新首页</a>
</footer>
<script>const DEFAULT_SCHOLAR = __DEFAULT__;</script>
<script>const UI_SETTINGS = __UI__;</script>
<script>__JS__</script>"""

