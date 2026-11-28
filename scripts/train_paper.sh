#!/bin/zsh
# Train the paper-craft LoRA, best overnight with other apps closed (needs about 13 GB).
# Run it again to carry on from the last checkpoint (saved every 100 steps).
# A fresh start cuts the pairs again, so new drawings in out/styles are included.
# To start over: rm -r out/lora_paper_v1
set -e
cd "${0:A:h}/.."
export HF_HUB_OFFLINE=1
MFLUX=out/mflux_env/bin
RUN=out/lora_paper_v1
PROMPT="Turn this isometric pixel-art city map into a handmade paper craft model, same layout and camera."

last=($RUN/checkpoints/*_checkpoint.zip(Nn))
if (( $#last )) && [[ ${last[-1]:t} != 0000000_* ]]; then
  echo "resuming from ${last[-1]}"
  caffeinate -i $MFLUX/mflux-train --resume ${last[-1]}
else
  rm -rf $RUN   # only step 0 in it, nothing trained yet
  uv run -q --with pillow --with numpy --with opencv-python-headless --with google-genai python scripts/style_pairs.py paper
  cp out/train_test/oost512.png out/train_paper/preview_1.png
  print -r -- "$PROMPT" > out/train_paper/preview_1.txt
  caffeinate -i $MFLUX/mflux-train --config out/train_paper_v1.json
fi

# draw places the model has not seen, to judge it in the morning
last=($RUN/checkpoints/*_checkpoint.zip(Nn))
unzip -o -j -q ${last[-1]} '*_adapter.safetensors' -d $RUN
adapter=($RUN/*_adapter.safetensors(Nn))
for n in oost512 nieuwe512 oost1024; do
  caffeinate -i $MFLUX/mflux-generate-flux2-edit --model flux2-klein-4b --quantize 8 --lora-paths ${adapter[-1]} \
    --image-paths out/train_test/$n.png --prompt "$PROMPT" --width ${n##*[a-z]} --height ${n##*[a-z]} \
    --steps 4 --seed 42 --output out/train_test/trained_$n.png || echo "test drawing $n failed; the trained model is safe in $RUN"
done
