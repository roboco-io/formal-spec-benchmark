module counter {
  var x: int
  action init = x' = 0
  action step = all { x < 3, x' = x + 1 }
  val inv = x < 3
}
