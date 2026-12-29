import { register } from "../registry";

register({
  name: "listening",
  summary: "Opens the /listening page",
  run: (_args, ctx) => {
    ctx.print("-> /listening", "sys");
    ctx.navigate("/listening");
  },
});
