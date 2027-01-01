# kanji-of-the-year-prediction

その年のニュース見出しから「今年の漢字」の上位20字を予測し、実際の投票ランキングとどの程度一致するかを検証する個人学習プロジェクト。

## 「今年の漢字」の決まり方

日本漢字能力検定協会が1995年に始めた企画で、2026年で32回目となる。Webサイトのほか、書店・図書館・学校などを通じて応募できる。応募数が最も多い一字が、毎年12月12日の「漢字の日」前後に京都の清水寺で発表される。[公式の企画説明](https://www.kanken.or.jp/kotoshinokanji/about/)

[1995年](https://www.kanken.or.jp/kotoshinokanji/former/1995.html)と[1996年](https://www.kanken.or.jp/kotoshinokanji/former/1996.html)の公式ページには10位まで、[1997年](https://www.kanken.or.jp/kotoshinokanji/former/1997.html)には20位まで掲載されている。今回の対象期間である2005〜2026年は各年の上位20字を使う。[過去の投票結果](https://www.kanken.or.jp/kotoshinokanji/former/)

## 対象期間と評価の分け方

| 期間 | 用途 | 公表ランキングの件数 |
| --- | --- | ---: |
| 2005〜2025年（21年） | 手法の比較・調整。追加学習を試す場合の学習用データ | 420件 |
| 2026年（1年） | 手法と評価条件を決めた後の最終評価 | 20件 |

公式の順位表を確認したところ、対象の22年は各年20字、合計440件だった。同じ漢字も年が違えば別の観測として数える。モデルや候補の選定には2026年の結果を使わない。過去の結果で学習する場合も、評価する年より前のデータだけで学習する。

## データ収集（`scraping/`）

Scrapyでニュース、漢字の情報、投票結果を収集する。初回の予測にはニュース見出しと漢字の意味を使う。評価に使う各字の順位・得票数と年ごとの総応募数は別に保存する。

### ニュース見出し

見出しだけでその年の出来事をどこまで捉えられるかを検証する。収集先にはライブドアニュースを選ぶ。[2005年1月の掲載例](https://news.livedoor.com/topics/detail/862276/)はあるが、全期間の網羅性は未確認。対象年を確定する前に、月ごとの取得件数と記事が欠けている日を調べる。Yahoo!ニュースは提供元ごとに掲載期間が異なり、期間後に記事が削除されるため、過去の見出しを集める対象から外す。[Yahoo!ニュースの掲載期間](https://support.yahoo-net.jp/PccNews/s/article/H000006479)

- **期間** — 各年の1月1日から、その年の「今年の漢字」が公式に発表された日の前日までを対象とする。日付は日本時間で扱う。
- **情報漏洩の防止** — 予測対象年の「今年の漢字」の選定や結果を直接扱う記事は除外する。
- **重複** — 正規化した記事URLが同じものは1件にまとめる。同じ出来事を伝える別の記事は、繰り返し報道されるほど印象に残るという仮説に基づき残す。
- **ジャンル** — 初回は全ジャンルを対象とし、取得時の分類をそのまま保存する。分類が欠けた記事も残し、初回の予測にはジャンルを使わない。

#### 掲載日の取得元

一覧に掲載日時があれば、その日付を使う。日時がない場合や値を読み取れない場合は、記事ページの `time[itemprop="datePublished"]` や構造化データの `datePublished` を確認する。どちらでも日付が分からない記事は保存を保留し、ほかの記事の収集を続ける。

2027年1月1日17時31分（日本時間）に、次の各カテゴリの1・2ページ目のHTMLを取得した。表は各ページの一覧20件のうち、掲載日時を示す `time.articleListDate[datetime]` があった件数。過去の全ページや今後の表示については未確認。

| カテゴリ | 1ページ目 | 2ページ目 |
| --- | ---: | ---: |
| ファッション（801） | [0 / 20](https://news.livedoor.com/article/category/801/) | [0 / 20](https://news.livedoor.com/article/category/801/?p=2) |
| ライフスタイル（802） | [0 / 20](https://news.livedoor.com/article/category/802/) | [0 / 20](https://news.livedoor.com/article/category/802/?p=2) |
| 恋愛（805） | [0 / 20](https://news.livedoor.com/article/category/805/) | [0 / 20](https://news.livedoor.com/article/category/805/?p=2) |
| 社会（4、比較用） | [20 / 20](https://news.livedoor.com/article/category/4/) | [20 / 20](https://news.livedoor.com/article/category/4/?p=2) |

上の3カテゴリでは、計120件すべてで `.articleListBody` の子要素は見出しと配信元だけだった。同日17時22〜23分に保存した各一覧の先頭記事では、記事ページでそれぞれ[ファッションは15時30分](https://news.livedoor.com/article/detail/33200857/)、[ライフスタイルは16時35分](https://news.livedoor.com/article/detail/33201064/)、[恋愛は15時00分](https://news.livedoor.com/article/detail/30303031/)の掲載日時を確認できた。

<details>
<summary>現在の一覧で件数を再確認する方法</summary>

表のリンクを開き、ブラウザの開発者ツールのコンソールで次を実行する。一覧は更新されるため、確認時と掲載記事が異なる場合がある。

```js
const items = [...document.querySelectorAll("ul.articleList > li:has(.articleListBody)")];
console.log({
  一覧件数: items.length,
  掲載日時あり: items.filter(item => item.querySelector("time.articleListDate[datetime]")).length,
  先頭記事URL: items[0]?.querySelector("a")?.href
});
```

</details>

#### 指定した開始年まで遡れないカテゴリ

2027年1月1日に[グラビア（217）の一覧](https://news.livedoor.com/article/category/217/)を確認したところ、掲載されていたのは[2013年11月29日の記事](https://news.livedoor.com/article/detail/8297738/)1件だけで、次ページへのリンクもなかった。

「カテゴリ 217 の一覧は 2013 で終了」という警告は、この一覧から指定した開始年（2005年）まで遡れなかったことを示す。ほかのカテゴリの収集は続ける。この一覧で取得できなかった期間に記事が存在したかどうかは未確認。

### 候補漢字と説明変数

[漢字ペディア](https://www.kanjipedia.jp/)から各字の意味を収集する。画数や学校で習う漢字かどうかが得票に関係するかは、初回の結果と比較して検証する。

候補集合は[常用漢字2,136字](https://www.bunka.go.jp/seisaku/kokugo_nihongo/kokugo_shisaku/joyokanjihyo_sakuin/pdf/3-1.pdf)と[JIS第1・第2水準漢字6,355字](https://www.bunka.go.jp/seisaku/bunkashingikai/kokugo/kokugo/kokugo_22/gijiyoshi.html)の2案。辞書から意味を取得できた割合、過去の上位字を含む割合、処理時間を比較して決める。

漢字の区分は時代によって変わる。例えば[2003年の1位「虎」](https://www.kanken.or.jp/kotoshinokanji/former/2003.html)は[2010年の常用漢字表改定で追加](https://www.mext.go.jp/b_menu/hakusho/nc/__icsFiles/afieldfile/2010/12/08/1299787_05_1.pdf#page=10)された。過去の得票傾向を分析するときは、どの時点の区分を使ったか記録する。

#### 公式順位表と漢字ペディアで字体が異なる場合

2005〜2026年の公式順位表に載った延べ440字を、辞書URLを使って漢字ペディアの総画数索引と照合した。表記が異なったのは、[2007年](https://www.kanken.or.jp/kotoshinokanji/former/2007.html)と[2014年](https://www.kanken.or.jp/kotoshinokanji/former/2014.html)の3位「嘘」の2件。どちらも[漢字ペディアの「噓」](https://www.kanjipedia.jp/kanji/0001445000)にリンクしており、同ページの異体字欄に「嘘」が載っている。

| 表記 | Unicode | 総画数 | JIS水準 |
| --- | --- | ---: | --- |
| 嘘（公式順位表） | `U+5618` | [14](https://kanji.sljfaq.org/k/u5618.html) | 第1水準 |
| [噓（辞書の見出し）](https://www.kanjipedia.jp/kanji/0001445000) | `U+5653` | 15 | 第3水準 |

`kanji_characters.kanji` には公式表記の「嘘」を保存し、画数とJIS水準も「嘘」の値を使う。意味と読みはリンク先の「噓」から取得する。この組み合わせに限り、取得時にも異体字欄に「嘘」があることを確認する。確認できない場合や別の表記不一致がある場合は、該当字と、その字を含む年の順位表の登録を保留する。

## DBの命名規則

テーブル名とカラム名には英小文字のスネークケースを使う。

| 対象 | 命名規則 | 例 |
| --- | --- | --- |
| テーブル | 複数形 | `news_articles`、`kanji_characters` |
| カラム | 単数形 | `title`、`vote_count` |
| 主キー | `id` | `voting_events.id` |
| 外部キー | `{参照先テーブルの単数形}_id` | `voting_event_id`、`kanji_character_id` |
| 日時（`TIMESTAMP`） | `{動詞の過去分詞}_at` | `collected_at` |
| 日付（`DATE`） | `{動詞の過去分詞}_on` | `published_on`、`closed_on` |
| 真偽値（`BOOLEAN`） | `is_foo`、`has_foo`、`can_foo` のいずれか | `is_joyo_kanji` |
| 種類・区分 | `{対象}_type`、`{対象}_category`。何を分類するか明記する | `reading_type`、`article_category` |
| 状態・ステータス | `{対象}_state`。何の状態か明記する | `collection_state` |

## RDB設計案

初回の検証には次の5表を使う。読みや用例を加えて予測精度を比較する場合は、[追加の2表](#読みと用例の追加テーブル)も使う。型は設計上の案で、DB製品は未定。CSVに出力する場合も1表につき1ファイルとし、日付は日本時間の `YYYY-MM-DD` で記録する。

各表の主キーはDB内で自動採番する `id` とする。

| テーブル | 1行の単位 | 主キー以外の一意制約 | 外部キー |
| --- | --- | --- | --- |
| `news_articles` | ライブドアニュースの1記事 | `article_url` | なし |
| `kanji_characters` | 漢字1字 | `kanji` | なし |
| `kanji_meanings` | 漢字の1語義 | `(kanji_character_id, sense_no)` | `kanji_character_id` → `kanji_characters.id` |
| `voting_events` | 1年の投票 | `year` | なし |
| `kanji_results` | ある年に入賞した1字 | `(voting_event_id, kanji_character_id)` | `voting_event_id` → `voting_events.id`、`kanji_character_id` → `kanji_characters.id` |

### ニュース記事（`news_articles`）

| カラム | 型 | NULL許容 | 内容 |
| --- | --- | --- | --- |
| `id` | INTEGER | 不可 | 主キー |
| `title` | TEXT | 不可 | 見出し |
| `published_on` | DATE | 不可 | 掲載日 |
| `article_url` | TEXT | 不可 | 正規化した記事URL（一意） |
| `is_result_article` | BOOLEAN | 不可 | その年の「今年の漢字」の選定・結果を直接扱うか。該当記事は予測から除く |
| `article_category_code` | INTEGER | 可 | 取得時のカテゴリ番号 |
| `article_category` | TEXT | 可 | カテゴリ番号に対応する名称の原表記 |
| `main_category` | TEXT | 可 | 記事の大分類の原表記 |
| `collected_at` | TIMESTAMP | 不可 | 記事情報の取得日時（日本時間） |

保存前に、記事の識別に影響しないと確認した追跡用パラメータをURLから除く。複数の一覧から同じ記事を取得した場合や再収集した場合は、`article_url` の一意制約で二重登録を防ぐ。

[2005年の一覧](https://web.archive.org/web/20050602011546id_/http://news.livedoor.com:80/)の「モバイル」と[現在の「ガジェット」](https://news.livedoor.com/article/category/29/)はどちらも番号が29だ。取得時の分類が掲載当時と同じとは限らないため、`article_category_code` に一意制約や外部キー制約を設けない。分類名が取れない場合は `NULL` とし、ジャンル別に分析するときに原表記を残したまま共通分類に対応付ける。

### 漢字（`kanji_characters`）

| カラム | 型 | NULL許容 | 内容 |
| --- | --- | --- | --- |
| `id` | INTEGER | 不可 | 主キー |
| `kanji` | TEXT | 不可 | 漢字1字 |
| `jis_level` | INTEGER | 不可 | JIS第1〜第4水準を1〜4で記録する。規格外は本表では0とする |
| `is_joyo_kanji` | BOOLEAN | 不可 | 基準日時点で常用漢字に含まれるか |
| `is_kyoiku_kanji` | BOOLEAN | 不可 | 基準日時点で教育漢字に含まれるか |
| `kanken_grade` | TEXT | 可 | 漢検の配当級。配当外の場合のみ `NULL` |
| `stroke_count` | INTEGER | 不可 | 総画数 |
| `classified_on` | DATE | 不可 | 漢字の区分を判定する基準日 |
| `dictionary_url` | TEXT | 不可 | 漢字ペディアの該当ページURL |

候補外の上位字にも同じ登録条件を適用する。漢字ペディアの該当ページURLや漢検の配当の有無が未確認の字は、確認が済むまで登録を保留する。

### 漢字の意味（`kanji_meanings`）

| カラム | 型 | NULL許容 | 内容 |
| --- | --- | --- | --- |
| `id` | INTEGER | 不可 | 主キー |
| `kanji_character_id` | INTEGER | 不可 | 漢字（外部キー → `kanji_characters.id`） |
| `sense_no` | INTEGER | 不可 | 漢字ごとの語義番号 |
| `meaning` | TEXT | 不可 | 漢字ペディアの「意味」欄にある1語義の説明文 |

該当ページのURLを確認できても意味を取得できなかった場合は、字を `kanji_characters` に残し、`kanji_meanings` には行を作らない。

### 年ごとの投票情報（`voting_events`）

「今年の漢字」の募集締切日・発表日・総応募数を年ごとに1行で保存する。各年の上位20字に共通する情報なので、漢字ごとの順位・得票数を記録する `kanji_results` から `voting_event_id` で参照する。

| カラム | 型 | NULL許容 | 内容 |
| --- | --- | --- | --- |
| `id` | INTEGER | 不可 | 主キー |
| `year` | INTEGER | 不可 | 投票の対象年 |
| `closed_on` | DATE | 不可 | 募集締切日 |
| `announced_on` | DATE | 不可 | 発表日 |
| `total_vote_count` | INTEGER | 不可 | 圏外の票も含む総応募数 |
| `source_url` | TEXT | 不可 | その年の投票結果を掲載した公式ページURL |

2005〜2026年の全22年について、公式資料から募集締切日と発表日を必ず取得する。どちらかが未確認の年は登録を保留し、全22年分が揃うまで収集完了としない。

初回の予測では発表日の前日までのニュースを使い、募集締切日までに絞った場合と比較する。対象年の総応募数（[2025年は189,122票](https://www.kanken.or.jp/kotoshinokanji/former/2025.html)）と `kanji_results` は評価にだけ使う。

### 漢字ごとの投票結果（`kanji_results`）

| カラム | 型 | NULL許容 | 内容 |
| --- | --- | --- | --- |
| `id` | INTEGER | 不可 | 主キー |
| `voting_event_id` | INTEGER | 不可 | 対象年の投票（外部キー → `voting_events.id`） |
| `kanji_character_id` | INTEGER | 不可 | 漢字（外部キー → `kanji_characters.id`） |
| `rank` | INTEGER | 不可 | 公式順位。同じ年の同順位を許す |
| `vote_count` | INTEGER | 不可 | その漢字の得票数 |

[2026年の「水」と「流」](https://www.kanken.or.jp/kotoshinokanji/former/2026.html)はともに2,244票で12位。同じ年に同じ漢字が重複しないようにし、同順位は許す。

得票率（%）は保存せず、評価時に `100.0 * vote_count / total_vote_count` で計算する。分母には圏外を含むその年の総応募数を使う。圏外の各字の得票数・得票率は不明として扱う。

### 初回の検証で確認すること

- **ニュースの欠落** — 月別の記事数を集計し、対象期間のカレンダーと掲載日を照合して記事がない日を探す。Scrapyの実行ログに対象日と成否を残し、取得失敗と区別できない日は未確認とする。日別の再取得を自動化する段階で収集履歴のテーブルを検討する。
- **漢字の情報** — `kanji_meanings` と `kanji_results` は `kanji_character_id` で同じ漢字を参照する。候補外の上位字も登録し、候補の抽出条件は別に決める。[「虎」の参考情報](https://www.kanjipedia.jp/kanji/0002039100)には過去の順位が載っているため、ベクトル化には辞書の「意味」欄だけを使う。
- **分類の変化** — ジャンルは記事に原表記で残す。漢字の区分は基準日時点の値とし、過去の区分を確認できない年の説明変数には使わない。

### 読みと用例の追加テーブル

初回は漢字の意味だけを使う。追加実験では、意味に読みを加えた場合と、意味に用例を加えた場合をそれぞれ初回と比較する。ここでの用例は、漢字ペディアの「下つき」と「その漢字から始まる言葉」に載っている語句を指す。

| テーブル | 1行の単位 | 主キー以外の一意制約 | 外部キー |
| --- | --- | --- | --- |
| `kanji_readings` | 漢字1字の読み1件 | `(kanji_character_id, reading_type, reading)` | `kanji_character_id` → `kanji_characters.id` |
| `kanji_words` | 漢字1字の掲載欄ごとの語句1件 | `(kanji_character_id, usage_type, word)` | `kanji_character_id` → `kanji_characters.id` |

#### 漢字の読み（`kanji_readings`）

| カラム | 型 | NULL許容 | 内容 |
| --- | --- | --- | --- |
| `id` | INTEGER | 不可 | 主キー |
| `kanji_character_id` | INTEGER | 不可 | 漢字（外部キー → `kanji_characters.id`） |
| `reading_type` | TEXT | 不可 | 読みの種類。`音読み` または `訓読み` |
| `reading` | TEXT | 不可 | 「音」「訓」欄に掲載された読み1件 |

同じ漢字に音読みが複数あれば、読みごとに行を分ける。訓読みも同様に扱う。該当する読みがない場合は行を作らない。

#### 漢字の用例（`kanji_words`）

| カラム | 型 | NULL許容 | 内容 |
| --- | --- | --- | --- |
| `id` | INTEGER | 不可 | 主キー |
| `kanji_character_id` | INTEGER | 不可 | 漢字（外部キー → `kanji_characters.id`） |
| `usage_type` | TEXT | 不可 | 掲載欄の区分。「下つき」は `下つき`、「その漢字から始まる言葉」は `先頭` |
| `word` | TEXT | 不可 | 掲載された語句の表記。括弧内の読みは含めない |

同じ欄に同じ表記の語句が複数の読みで載っていても1行だけ保存する。例えば「竜虎」には「リュウコ」「リョウコ」の読みがあるが、「虎」の下つきとして保存する語句は「竜虎」1件になる。

#### 予測用に漢字1字の情報をまとめる例

[漢字ペディアの「虎」](https://www.kanjipedia.jp/kanji/0002039100)から、説明用に次のデータだけを取り出す。

| テーブル | 保存するデータ | 行数 |
| --- | --- | ---: |
| `kanji_meanings` | 「虎」の意味の説明文 | 1 |
| `kanji_readings` | 音読み「コ」、訓読み「とら」 | 2 |
| `kanji_words` | 下つき「猛虎」「竜虎」、先頭「虎穴」 | 3 |

3表を `kanji_character_id` だけで結合すると、読みと用例の全組み合わせができる。結果は1 × 2 × 3 ＝ 6行になり、そのまま文章にすると同じ説明文が6回入る。

そこで、予測用データを作るときは、使う表ごとに `kanji_character_id` でグループ化する。語義は `sense_no` 順に連結し、読みと用例はそれぞれ一覧にまとめる。各表が漢字1字につき最大1行になってから、`kanji_characters.id` を基準に左外部結合する。これで読みや用例がない字も残る。

| 漢字 | 意味 | 読み | 用例 |
| --- | --- | --- | --- |
| 虎 | 説明文1件 | コ、とら | 猛虎、竜虎、虎穴 |

## 学習・推論（`modeling/`）

最初に試すのは、ニュースの見出しと漢字の意味が近いほど、その漢字に票が集まるという仮説だ。学習済みの[Sentence-BERT（SBERT）](https://aclanthology.org/D19-1410/)で以下を試し、結果を見て手法の継続やPyTorchでの追加学習を検討する。

1. **文章をベクトル化する。** 同じSBERTモデルで、各見出しと各漢字の説明文をベクトルに変換する。SBERTでは、BERTが出力する各トークンのベクトルをプーリング（集約）し、文章全体を表すベクトルを作る。
2. **年間関連度を求める。** 初回は漢字ごとに各語義の説明を一つの文章にまとめ、各見出しとのコサイン類似度を計算する。その年の対象見出し全件に対する平均を年間スコアとする。
3. **上位20字を予測する。** 年内の候補全体でスコアの大小関係を保って正規化し、上位20字を選ぶ。このスコアはニュースとの関連度を表す。得票率を推定する場合は、関連度から得票率への変換を別途検証する。
4. **公式結果と照合する。** 1位の的中、上位20字の一致数、共通する漢字の順位差を年ごとに確認する。候補に含まれなかった公式上位字も一致数の評価対象に含める。
