# 客ひとり　舟を漕げなくなる瞬間

[旧版](../book.pdf) ｜ [試作](trial.pdf) ｜ [再校](book.pdf) ｜ [手だけの比較](hand.jpg) ｜ [川](river.jpg) ｜ [写植](lettering.jpg)

左から旧版、試作、再校。手だけの比較は左が旧版、右が差し替え。参照元は ../art/。以下は生成指示の要約。全4回、参照再作画のため周辺の線も変わる。

- 29.png → release.png。P4の父の薬指と小指を重力に従わせ、震えを一つに絞る。指を大きく開いた旧版の能動的な印象を弱める。
- 09.png → water.png。離岸後の杭を消す。波が海のように高く、中段とつながらず不採用。同じ09.pngから遠岸と穏やかな川面を残す river.png を再生成。
- 31.png → arrival.png。P1端の孤立した手を除き、包み全体を上段と同じ右手に持たせる。

P2は吹き出しを縮めた試作で「一文。」が逆順にも読めた。再校は縦一列を指定して絵の切り取り位置を変更。掌の下が少し切れる。P8は父の顎に触れた尾を短くした。

別々の空の作業先で再構築する。

```sh
python -m examples.release /tmp/ferry-trial --trial
python -m examples.release /tmp/ferry-proof
```

output/ に候補比較、分離PNG、校正PDF、素材ハッシュの [changes.json](changes.json) を出力。acting/ は写植変更前。24枚中21枚を再利用し、写植後の素材変更がないことも検査する。
