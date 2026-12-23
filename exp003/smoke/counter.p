// Counter that must stay below 3 but counts up to 3.
event eInc;

machine Counter {
  var count: int;

  start state Counting {
    entry {
      count = 0;
      send this, eInc;
    }
    on eInc do {
      count = count + 1;
      assert count < 3, "count reached 3";
      if (count < 3) {
        send this, eInc;
      }
    }
  }
}

test tcCounter [main=Counter]: { Counter };
