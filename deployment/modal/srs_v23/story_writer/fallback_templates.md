Prop rule: every prop named in a narration is declared in that beat's Prop column. Exception: the wish beat
may name the goal prop (the thing the story sets out to find) without declaring it, so that the layers engine
does not draw it before the story reaches it. Every later beat declares every prop that is present.

## walker4 (dog, cat, other four-legged animals)

`{call}` = chú (cô for a female character). "bạn" is not allowed, because alone it reads as "you".

| Beat | Narration | Action | Prop | Part |
|---|---|---|---|---|
| wish | {intro} muốn tìm một bông hoa. Nắng sớm trải khắp khu vườn nhỏ. | enter | – | – |
| obstacle | {name}, {call} {subject} nhỏ, dừng bên vũng nước. Lối đi của {name} ngập nước. Bờ cỏ bên kia vẫn còn khô ráo. | stay | puddle | – |
| try | {name} đi theo lối mòn bên vườn. {name} đặt chân thật nhẹ. Lối này dẫn tới bãi cỏ. | cross | – | chân |
| retry | {name} đi tới bãi cỏ xanh mát. Hoa vàng nở trên bãi cỏ rộng. Bông hoa đợi {name} ở ngay phía trước. | go_to | flower | – |
| success | {name} đã đến bên bông hoa vàng. Cánh hoa rung nhẹ bên {call} {subject} nhỏ. {name} vui lắm vì đã tìm được hoa. | stay | flower | – |

No part: try, sentence 2 = "{name}, {call} {subject} nhỏ, đi bộ thật cẩn thận."

## walker2 (person)

`{call}` = bé. Never "con".

| Beat | Narration | Action | Prop | Part |
|---|---|---|---|---|
| wish | {intro} muốn ngắm khóm hoa. Hoa nở ở cuối vườn. | enter | – | – |
| obstacle | {Subject} dừng trước đám lá rụng. Lá phủ kín lối quen. | stay | fallen_leaves | – |
| try | {name} thử đi qua bãi cỏ. {name} đặt chân thật nhẹ. | cross | – | chân |
| retry | {Subject} thử đi tiếp theo lối thoáng. Khóm hoa hiện ra. | go_to | flower | – |
| success | {name} đã đến bên khóm hoa. {name} giơ tay vẫy chào. | wave | flower | tay |

No part: try, sentence 2 = "Cỏ xanh mềm dưới lối đi." Success (no arms): "{name} đứng yên ngắm hoa." with action `stay`.

## flyer (bird, butterfly, bee; not crawling insects)

`{call}` = chú.

| Beat | Narration | Action | Prop | Part |
|---|---|---|---|---|
| wish | {intro} muốn ngắm cầu vồng. Gió nhẹ lay cành cây. | land_on | perch_branch | – |
| obstacle | {Subject} đậu lại trên cành. Mây xám che kín trời. | stay | perch_branch, cloud | – |
| try | {name} dang rộng đôi cánh. {name} thử bay lên cao. | rise | – | cánh |
| retry | {Subject} thử bay vòng qua mây. Nắng chiếu qua một khe mây. | cross | cloud | – |
| success | {name} đã thấy cầu vồng rực rỡ. Rồi {name} đáp xuống cành cây. | land_on | perch_branch, rainbow | – |

No part: try, sentence 1 = "Gió trên cao vẫn lạnh." (the wing sentence is sentence 1)

## swimmer (fish)

`{call}` = chú.

| Beat | Narration | Action | Prop | Part |
|---|---|---|---|---|
| wish | {intro} muốn tìm viên sỏi trắng. Nắng soi xuống đáy hồ. | enter | – | – |
| obstacle | {Subject} dừng trước đám rong. Rong che khuất đáy hồ phía trước. | stay | seaweed | – |
| try | {name} thử lặn xuống thấp. Đám rong vẫn che tầm nhìn. | descend | seaweed | – |
| retry | {Subject} thử bơi vòng bên mép rong. Viên sỏi trắng hiện ra sau đám rong. | go_to | white_pebble, seaweed | – |
| success | {name} đã tìm được viên sỏi trắng. Mặt hồ lấp lánh khi {name} bơi về. | leave | white_pebble | – |

## vehicle (road vehicles only: car, bus, truck)

`{call}` = chiếc. No feelings. `{call}` is never used alone. Train, boat and plane need their own templates.

| Beat | Narration | Action | Prop | Part |
|---|---|---|---|---|
| wish | {intro} lên đường tới chợ. Chợ ở bên kia đồi. | enter | – | – |
| obstacle | {Subject} dừng trước cành cây khô. Cành khô chắn giữa lối đi. | stay | dry_branch | – |
| try | {name} thử lăn bánh qua cành khô. Bánh xe lăn chậm từng vòng. | cross | dry_branch | bánh xe |
| retry | {Subject} thử đi tiếp qua đồi. Những sạp hàng dần hiện ra. | cross | market_stall | – |
| success | {name} đã tới chợ an toàn. Rồi {name} đỗ dưới bóng mát. | stay | market_stall | – |

No part: try, sentence 2 = "Lối vòng vẫn còn hẹp."

## static (flower, tree; house and other objects)

`{call}` ∈ {cây, bông hoa, ngôi nhà} (flower, tree, house). No travel, no feelings. The weather carries the story.
Plants may use `bob`; a house or other object uses `stay` in every scene.

| Beat | Narration | Action (plant / object) | Prop | Part |
|---|---|---|---|---|
| wish | {intro} đứng giữa khu vườn nhỏ. Mây xám trôi ngang trời. | stay / stay | cloud | – |
| obstacle | Mưa rơi quanh {subject}. Cả khu vườn lạnh và ướt. | bob / stay | raindrops | – |
| try | {name} đứng vững dưới mưa. Những giọt nước vẫn rơi. | bob / stay | raindrops | – |
| retry | Gió đẩy mây ra xa {subject}. Một vệt sáng dần hé ra. | stay / stay | cloud | – |
| success | Nắng ấm chiếu lên {name}. Cầu vồng sáng lên trên vườn. | stay / stay | rainbow | – |

## Fixed values of {intro}, {subject}, {Subject} (all kinds)

These are the only values the code renders; `approved_values` in `fallback.py` refuses anything else
(a call word outside the list below, or an intro that is not built from the drawn subject, the call word
and the name).

| Field | Value |
|---|---|
| `{name}` | the character name from the adult idea, unchanged |
| `{subject}` | one of the approved words below, lower case; the drawn label is written in that word ("ô tô" and "xe buýt" as "xe", "bông hoa" as "hoa"); a label with no approved word has no template |
| `{Subject}` | the same word with the first letter in capitals ("Chó", "Bé", "Xe", "Hoa"); for a person always "Bé", never "Người" |
| `{intro}` | the first mention, one of: "{Subject-form} {name}" where the subject form is the label itself, the call word alone (when the call word already names the subject), or "{call} {core word of the label}"; for example "Chú chó Na", "Bé gái Na", "Chiếc ô tô Bo", "Bông hoa Na" |
| `{subject}` / `{Subject}` by kind | walker4: chó, mèo / Chó, Mèo; walker2 (person): bé / Bé; flyer (bird): chim / Chim; swimmer (fish): cá / Cá; vehicle: xe / Xe; static: hoa, cây, nhà / Hoa, Cây, Nhà. `approved_values` in `fallback.py` refuses any other value |
| `{call}` by kind | walker4: chú, or cô for a female character (the code has no source for gender, so it renders chú); walker2: bé; flyer: chú; swimmer: chú; vehicle: chiếc (road vehicles only); static: cây, bông hoa or ngôi nhà |

`{subject}` appears only inside a sentence led by the name or a call word ("{name}, {call} {subject} nhỏ, …"), never as the bare sentence subject after the first mention.
